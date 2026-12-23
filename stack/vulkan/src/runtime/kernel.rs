// SPDX-License-Identifier: Apache-2.0

//! Launching a module of `ptx::translate`: the parameters are push constants, and a buffer is passed as its
//! address (`bufferDeviceAddress`, Vulkan 1.2).

use super::*;
use crate::ptx::WORKGROUP_SIZE;

const VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_FLAGS_INFO: u32 = 1_000_060_000;
const VK_STRUCTURE_TYPE_BUFFER_DEVICE_ADDRESS_INFO: u32 = 1_000_244_001;
const VK_BUFFER_USAGE_SHADER_DEVICE_ADDRESS_BIT: u32 = 0x0002_0000;
const VK_MEMORY_ALLOCATE_DEVICE_ADDRESS_BIT: u32 = 0x2;
/// The push constant bytes that every device has.
const PUSH_LIMIT: usize = 128;

/// An argument of a kernel, in the order of its parameters.
pub enum Arg<'a> {
    /// A buffer of 32-bit values: the kernel gets its address, and what it wrote is copied back.
    Buffer(&'a mut [u32]),
    /// A `.u32` or `.f32` parameter, as its bits.
    Word(u32),
}

#[repr(C)]
struct VkMemoryAllocateFlagsInfo {
    s_type: u32,
    p_next: *const c_void,
    flags: u32,
    device_mask: u32,
}

#[repr(C)]
pub(super) struct VkBufferDeviceAddressInfo {
    s_type: u32,
    p_next: *const c_void,
    buffer: VkBuffer,
}

pub(super) type FnGetBufferDeviceAddress = unsafe extern "system" fn(VkDevice, *const VkBufferDeviceAddressInfo) -> u64;

/// What one launch creates, destroyed when it ends.
struct Launch<'a> {
    device: &'a VulkanDevice,
    buffers: Vec<BufferAlloc>,
    module: VkShaderModule,
    layout: VkPipelineLayout,
    pipeline: VkPipeline,
    command: VkCommandBuffer,
}

impl Drop for Launch<'_> {
    fn drop(&mut self) {
        let d = self.device;
        // SAFETY: every handle that is not 0 was made by this device and is destroyed once, after the queue is idle.
        unsafe {
            if !self.command.is_null() {
                (d.free_command_buffers)(d.device, d.command_pool, 1, &self.command);
            }
            if self.pipeline != 0 {
                (d.destroy_pipeline)(d.device, self.pipeline, ptr::null());
            }
            if self.layout != 0 {
                (d.destroy_pipeline_layout)(d.device, self.layout, ptr::null());
            }
            if self.module != 0 {
                (d.destroy_shader_module)(d.device, self.module, ptr::null());
            }
        }
        for buffer in self.buffers.drain(..) {
            d.destroy_buffer_alloc(buffer);
        }
    }
}

impl VulkanDevice {
    /// A buffer that holds `data` and can be reached by its address.
    fn address_buffer(&self, data: &[u32]) -> Result<(BufferAlloc, u64), Error> {
        let get_address = self
            .get_buffer_device_address
            .ok_or_else(|| Error::Unavailable("the device was not opened with `open_for_kernels`".to_string()))?;
        let size = (data.len() as u64 * 4).max(4);
        let info = VkBufferCreateInfo {
            s_type: VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO,
            p_next: ptr::null(),
            flags: 0,
            size,
            usage: VK_BUFFER_USAGE_STORAGE_BUFFER_BIT | VK_BUFFER_USAGE_SHADER_DEVICE_ADDRESS_BIT,
            sharing_mode: VK_SHARING_MODE_EXCLUSIVE,
            queue_family_index_count: 0,
            p_queue_family_indices: ptr::null(),
        };
        let mut alloc = BufferAlloc { buffer: 0, memory: 0 };
        // SAFETY: a valid create info and output.
        check("vkCreateBuffer", unsafe { (self.create_buffer)(self.device, &info, ptr::null(), &mut alloc.buffer) })?;
        let result = (|| {
            let mut req = VkMemoryRequirements { size: 0, alignment: 0, memory_type_bits: 0 };
            // SAFETY: the buffer was just created.
            unsafe { (self.get_buffer_memory_requirements)(self.device, alloc.buffer, &mut req) };
            let flags = VkMemoryAllocateFlagsInfo {
                s_type: VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_FLAGS_INFO,
                p_next: ptr::null(),
                flags: VK_MEMORY_ALLOCATE_DEVICE_ADDRESS_BIT,
                device_mask: 0,
            };
            let allocate = VkMemoryAllocateInfo {
                s_type: VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO,
                p_next: (&raw const flags).cast(),
                allocation_size: req.size,
                memory_type_index: self.find_host_memory_type(req.memory_type_bits)?,
            };
            // SAFETY: the structures outlive the call.
            check("vkAllocateMemory", unsafe {
                (self.allocate_memory)(self.device, &allocate, ptr::null(), &mut alloc.memory)
            })?;
            // SAFETY: new memory of at least the buffer's size.
            check("vkBindBufferMemory", unsafe { (self.bind_buffer_memory)(self.device, alloc.buffer, alloc.memory, 0) })?;
            let mut mapped: *mut c_void = ptr::null_mut();
            // SAFETY: the memory is host visible and `size` long.
            check("vkMapMemory", unsafe { (self.map_memory)(self.device, alloc.memory, 0, size, 0, &mut mapped) })?;
            // SAFETY: `data.len() * 4` bytes are mapped.
            unsafe {
                ptr::copy_nonoverlapping(data.as_ptr(), mapped.cast::<u32>(), data.len());
                (self.unmap_memory)(self.device, alloc.memory);
            }
            let info = VkBufferDeviceAddressInfo {
                s_type: VK_STRUCTURE_TYPE_BUFFER_DEVICE_ADDRESS_INFO,
                p_next: ptr::null(),
                buffer: alloc.buffer,
            };
            // SAFETY: the buffer has the address usage and bound memory.
            Ok(unsafe { get_address(self.device, &info) })
        })();
        match result {
            Ok(address) => Ok((alloc, address)),
            Err(error) => {
                self.destroy_buffer_alloc(alloc);
                Err(error)
            }
        }
    }

    /// Launches a module of `ptx::translate` with at least `threads` threads and waits for it.
    ///
    /// # Safety
    ///
    /// The module reads and writes the addresses it computes, and nothing checks them: with these arguments and
    /// this number of threads, rounded up to whole workgroups, it has to stay inside the buffers. The
    /// arguments have to be the kernel's parameters.
    pub unsafe fn run_kernel(&self, spv: &[u32], args: &mut [Arg<'_>], threads: u32) -> Result<(), Error> {
        if args.len() * 8 > PUSH_LIMIT {
            return Err(Error::InvalidInput("more parameters than the push constants hold".to_string()));
        }
        let groups = threads.div_ceil(WORKGROUP_SIZE);
        if groups > self.max_compute_work_group_count_x {
            return Err(Error::InvalidInput("more threads than the device launches along x".to_string()));
        }
        if groups == 0 {
            return Ok(());
        }
        let mut launch =
            Launch { device: self, buffers: Vec::new(), module: 0, layout: 0, pipeline: 0, command: ptr::null_mut() };
        let mut push = vec![0u8; (args.len() * 8).max(8)];
        for (at, arg) in args.iter().enumerate() {
            let value = match arg {
                Arg::Buffer(data) => {
                    let (alloc, address) = self.address_buffer(data)?;
                    launch.buffers.push(alloc);
                    address
                }
                Arg::Word(word) => u64::from(*word),
            };
            push[at * 8..at * 8 + 8].copy_from_slice(&value.to_le_bytes());
        }
        let module = VkShaderModuleCreateInfo {
            s_type: VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO,
            p_next: ptr::null(),
            flags: 0,
            code_size: spv.len() * 4,
            p_code: spv.as_ptr(),
        };
        // SAFETY: `code_size` bytes are at `p_code`.
        check("vkCreateShaderModule", unsafe {
            (self.create_shader_module)(self.device, &module, ptr::null(), &mut launch.module)
        })?;
        let range = VkPushConstantRange { stage_flags: VK_SHADER_STAGE_COMPUTE_BIT, offset: 0, size: push.len() as u32 };
        let layout = VkPipelineLayoutCreateInfo {
            s_type: VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO,
            p_next: ptr::null(),
            flags: 0,
            set_layout_count: 0,
            p_set_layouts: ptr::null(),
            push_constant_range_count: 1,
            p_push_constant_ranges: &range,
        };
        // SAFETY: a valid create info and output.
        check("vkCreatePipelineLayout", unsafe {
            (self.create_pipeline_layout)(self.device, &layout, ptr::null(), &mut launch.layout)
        })?;
        let pipeline = VkComputePipelineCreateInfo {
            s_type: VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO,
            p_next: ptr::null(),
            flags: 0,
            stage: VkPipelineShaderStageCreateInfo {
                s_type: VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO,
                p_next: ptr::null(),
                flags: 0,
                stage: VK_SHADER_STAGE_COMPUTE_BIT,
                module: launch.module,
                p_name: c"main".as_ptr(),
                p_specialization_info: ptr::null(),
            },
            layout: launch.layout,
            base_pipeline_handle: 0,
            base_pipeline_index: -1,
        };
        // SAFETY: a valid create info and output.
        check("vkCreateComputePipelines", unsafe {
            (self.create_compute_pipelines)(self.device, 0, 1, &pipeline, ptr::null(), &mut launch.pipeline)
        })?;
        let allocate = VkCommandBufferAllocateInfo {
            s_type: VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO,
            p_next: ptr::null(),
            command_pool: self.command_pool,
            level: VK_COMMAND_BUFFER_LEVEL_PRIMARY,
            command_buffer_count: 1,
        };
        // SAFETY: a valid allocate info and output.
        check("vkAllocateCommandBuffers", unsafe {
            (self.allocate_command_buffers)(self.device, &allocate, &mut launch.command)
        })?;
        let begin = VkCommandBufferBeginInfo {
            s_type: VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO,
            p_next: ptr::null(),
            flags: VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT,
            p_inheritance_info: ptr::null(),
        };
        let host_read = VkMemoryBarrier {
            s_type: VK_STRUCTURE_TYPE_MEMORY_BARRIER,
            p_next: ptr::null(),
            src_access_mask: VK_ACCESS_SHADER_WRITE_BIT,
            dst_access_mask: VK_ACCESS_HOST_READ_BIT,
        };
        let command = launch.command;
        // SAFETY: the command buffer is recorded once, with the pipeline and layout made above.
        unsafe {
            check("vkBeginCommandBuffer", (self.begin_command_buffer)(command, &begin))?;
            (self.cmd_bind_pipeline)(command, VK_PIPELINE_BIND_POINT_COMPUTE, launch.pipeline);
            (self.cmd_push_constants)(
                command,
                launch.layout,
                VK_SHADER_STAGE_COMPUTE_BIT,
                0,
                push.len() as u32,
                push.as_ptr().cast(),
            );
            (self.cmd_dispatch)(command, groups, 1, 1);
            // Waiting for the queue does not make shader writes visible to the host; this does.
            (self.cmd_pipeline_barrier)(
                command,
                VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,
                VK_PIPELINE_STAGE_HOST_BIT,
                0,
                1,
                &host_read,
                0,
                ptr::null(),
                0,
                ptr::null(),
            );
            check("vkEndCommandBuffer", (self.end_command_buffer)(command))?;
        }
        let submit = VkSubmitInfo {
            s_type: VK_STRUCTURE_TYPE_SUBMIT_INFO,
            p_next: ptr::null(),
            wait_semaphore_count: 0,
            p_wait_semaphores: ptr::null(),
            p_wait_dst_stage_mask: ptr::null(),
            command_buffer_count: 1,
            p_command_buffers: &command,
            signal_semaphore_count: 0,
            p_signal_semaphores: ptr::null(),
        };
        // SAFETY: the command buffer has been recorded; the caller vouches for what the module reaches.
        unsafe {
            check("vkQueueSubmit", (self.queue_submit)(self.queue, 1, &submit, 0))?;
            check("vkQueueWaitIdle", (self.queue_wait_idle)(self.queue))?;
        }
        let mut buffers = launch.buffers.iter();
        for arg in args.iter_mut() {
            if let Arg::Buffer(data) = arg
                && let Some(alloc) = buffers.next()
            {
                let mut mapped: *mut c_void = ptr::null_mut();
                let size = (data.len() as u64 * 4).max(4);
                // SAFETY: the memory is host visible and coherent, `size` long, and the queue is idle.
                unsafe {
                    check("vkMapMemory", (self.map_memory)(self.device, alloc.memory, 0, size, 0, &mut mapped))?;
                    ptr::copy_nonoverlapping(mapped.cast::<u32>(), data.as_mut_ptr(), data.len());
                    (self.unmap_memory)(self.device, alloc.memory);
                }
            }
        }
        Ok(())
    }
}
