# What the model covers

## What our start code relies on

`start` in `rattle/compiler/backend/windows/src/routines.rt` is the first code that runs. Each line is something that it needs to be true. "Gap" means that the model does not say it.

| # | What `start` does or needs | In the model |
|---|---|---|
| 1 | It is at the entry point, and can be read and executed | `starts_at_entry`; `section_bytes` with `sections_kept`; `section_executable` with `rights_kept`; together `byte_at_start` |
| 2 | `and rsp, -16`: no alignment is needed at the entry | Nothing to assume. `EnteredAsFunction` is there for other code |
| 3 | The calls push below `rsp`: that memory is there | `rsp_in_stack` with `stack_usable`. **Gap:** how large `room` is. It is a parameter, and no page gives a number |
| 4 | `STACK_BYTES`, 8 MiB, is the size of the first stack | `stackReserve` has the header's number. Not compared with the constant: `start` only stores it, as the default for new threads. **Gap:** that Windows reserves as much |
| 5 | `record_settings` writes to variables | `section_writable` with `rights_kept` |
| 6 | Variables that the file does not hold are zero | `section_bytes` with `sections_kept` |
| 7 | `fill_in_pointers` reads the list of pointers and writes to variables, by the image's own address | As 1 and 5, with `base`. The image has no relocation (`noRelocations`), so the loader changes no pointer. **Gap:** that the list names only places in variables is about our linker |
| 8 | `mov rax, gs:[0x10]` gives the lowest committed address of the stack | `stack_limit`. No page says it |
| 9 | `r15` is that address, the reserve and 64 KiB: all pages from there to `rsp` are committed | `stack_committed`, `stack_usable`, `stack_limit` |
| 10 | Windows keeps two pages as guards, so 8 MiB less two pages can be committed | `stack_committed` takes the header's number as it is. **Gap:** S speaks of one guard page, so that Windows grants this much is not covered by itself |
| 11 | `rbp` and `r14` are set and no register is saved: nothing is returned to | Nothing to assume. The model says that registers other than `rip` and `rsp` are unknown |
| 12 | `fills.make_tables` calls code in the image and writes to variables | As 1, 5 and 6 |
| 13 | With callbacks: `TlsAlloc` and `TlsSetValue` work, and a new slot is zero | **Gap.** Neither this model nor `win-user` has them |
| 14 | `call_import` reads a slot of the import address table and calls the address | `slots_filled`, `targets_outside`. That the slots are the ones that the code uses is about our linker: `slots` names each one's function |
| 15 | `SetErrorMode` and `TerminateProcess` do what their pages say | **Gap** here. `../../win-user` has the functions that it covers, and nothing joins the two models yet |
| 16 | A call keeps the registers that the x64 convention names, and uses 32 bytes above the return address | **Gap** here and in `win-user` |
| 17 | The direction flag is 0: `start` never clears it | `direction_clear`. No page says it |
| 18 | Floating point rounds to nearest, with all exceptions masked | `mxcsr_control`, `x87_control` |
| 19 | No other thread changes the program's memory | Up to the entry: `sections_kept`. **Gap:** after it. Threads of Windows itself may still run in the process |

## Not said

- What the page of headers holds, and what the rest of a section's last page holds behind VirtualSize.
- The registers but for `rip`, `rsp`, and parts of MXCSR, the x87 control word and the flags. The status bits of MXCSR, the x87 stack and the vector registers may hold anything.
- The stack above `rsp`, such as the address to which the entry point could return.
- The reserved part of the stack below `stackLow`: that the stack grows, and what a guard page does.
- Standard handles, the command line and the environment.
- Threads that `CreateThread` starts.
- Which DLL a name finds, and that the function at an address does what its page says.
- That Windows starts an accepted file. It may refuse it, for example if a function is missing.

## Refused files

`parse` refuses each file that is not in the form of `mapped` in `rattle/compiler/backend/pe`, though Windows may run it: other alignments, a fixed address or relocations, imports by number, bound or delayed imports, thread-local storage with callbacks, a load configuration, DLLs. `pe::write`, with a FileAlignment of 512, makes such files too.

These fields are not looked at, and no page says that the loader acts on them in a program: the time stamp, the symbol table's place, the versions of linker and image, SizeOfCode and its neighbours, BaseOfCode, CheckSum (P: checked for drivers and some DLLs), the heap's sizes, the names of sections, and their relocations and line numbers.
