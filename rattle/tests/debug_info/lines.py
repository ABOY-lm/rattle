# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Just enough of an ELF and DWARF 5 reader to check the line tables of `rattle build -g`, so the test
needs no binutils.

    lines.py loaded FILE           each loaded segment's header, and the place, size and hash of what it
                                   shows of the file
    lines.py prefix FILE           where the section headers start; fails if a segment shows a byte there
                                   or after
    lines.py unloaded FILE         the .debug_* sections; fails if a segment shows one, or one is missing
    lines.py line FILE SYMBOL      the file, line and column of the row at the function SYMBOL's address
    lines.py symbols FILE          each function symbol and its address
"""

import hashlib
import struct
import sys

PAGE = 4096
PT_LOAD = 1
SHF_ALLOC = 2
STT_FUNC = 2
DEBUG_SECTIONS = [".debug_abbrev", ".debug_info", ".debug_line"]


class Elf:
    def __init__(self, path):
        with open(path, "rb") as file:
            self.bytes = file.read()
        if self.bytes[:4] != b"\x7fELF":
            sys.exit(f"{path} isn't an ELF file")
        (self.phoff, self.shoff) = struct.unpack_from("<QQ", self.bytes, 32)
        (self.phentsize, self.phnum, self.shentsize, self.shnum, self.shstrndx) = struct.unpack_from(
            "<HHHHH", self.bytes, 54
        )

    def segments(self):
        for index in range(self.phnum):
            at = self.phoff + index * self.phentsize
            kind, flags, offset, address, _, file_size, memory_size, _ = struct.unpack_from(
                "<IIQQQQQQ", self.bytes, at
            )
            yield kind, offset, file_size, address, memory_size

    def sections(self):
        names = self.section_header(self.shstrndx)
        for index in range(self.shnum):
            header = self.section_header(index)
            yield self.string(names["offset"], header["name"]), header

    def section_header(self, index):
        at = self.shoff + index * self.shentsize
        name, kind, flags, address, offset, size, link, info, _, _ = struct.unpack_from(
            "<IIQQQQIIQQ", self.bytes, at
        )
        return {"name": name, "kind": kind, "flags": flags, "address": address, "offset": offset,
                "size": size, "link": link}

    def section(self, wanted):
        for name, header in self.sections():
            if name == wanted:
                return self.bytes[header["offset"]:header["offset"] + header["size"]], header
        sys.exit(f"the file has no {wanted}")

    def string(self, start, offset):
        end = self.bytes.index(b"\0", start + offset)
        return self.bytes[start + offset:end].decode()

    def functions(self):
        symbols, header = self.section(".symtab")
        names = self.section_header(header["link"])["offset"]
        for at in range(24, len(symbols), 24):
            name, info, _, _, address, size = struct.unpack_from("<IBBHQQ", symbols, at)
            if info & 0xF == STT_FUNC:
                yield self.string(names, name), address, size


def unsigned(data, at):
    value, shift = 0, 0
    while True:
        byte = data[at]
        at += 1
        value |= (byte & 0x7F) << shift
        shift += 7
        if byte < 0x80:
            return value, at


def signed(data, at):
    value, shift = 0, 0
    while True:
        byte = data[at]
        at += 1
        value |= (byte & 0x7F) << shift
        shift += 7
        if byte < 0x80:
            return (value - (1 << shift) if byte & 0x40 else value), at


def string(data, at):
    end = data.index(b"\0", at)
    return data[at:end].decode(), end + 1


def entries(data, at):
    """A list of directories or files, each a dict by content type. Only the forms that Rattle writes."""
    count, at = data[at], at + 1
    formats = []
    for _ in range(count):
        content, at = unsigned(data, at)
        form, at = unsigned(data, at)
        formats.append((content, form))
    number, at = unsigned(data, at)
    found = []
    for _ in range(number):
        entry = {}
        for content, form in formats:
            if form == 0x08:
                entry[content], at = string(data, at)
            elif form == 0x0F:
                entry[content], at = unsigned(data, at)
            else:
                sys.exit(f"form {form:#x} isn't read here")
        found.append(entry)
    return found, at


def rows(data):
    """Each row of each line table: address, file, line, column, and whether it ends a sequence."""
    at = 0
    while at < len(data):
        (length,) = struct.unpack_from("<I", data, at)
        end = at + 4 + length
        version, address_size, _, header_length = struct.unpack_from("<HBBI", data, at + 4)
        if version != 5 or address_size != 8:
            sys.exit(f"a line table of version {version} isn't read here")
        at += 12
        program = at + header_length
        _, _, default_is_stmt, line_base, line_range, opcode_base = struct.unpack_from("<BBBbBB", data, at)
        lengths = data[at + 6:at + 5 + opcode_base]
        _, at = entries(data, at + 5 + opcode_base)
        files, at = entries(data, at)
        if at != program:
            sys.exit("the line table's header has another length")

        address, file, line, column = 0, 1, 1, 0
        while at < end:
            opcode, at = data[at], at + 1
            if opcode >= opcode_base:
                adjusted = opcode - opcode_base
                address += adjusted // line_range
                line += line_base + adjusted % line_range
                yield address, files[file][1], line, column, False
            elif opcode == 0:
                size, at = unsigned(data, at)
                extended = data[at]
                if extended == 1:
                    yield address, files[file][1], line, column, True
                    address, file, line, column = 0, 1, 1, 0
                elif extended == 2:
                    (address,) = struct.unpack_from("<Q", data, at + 1)
                at += size
            elif opcode == 1:
                yield address, files[file][1], line, column, False
            elif opcode == 2:
                step, at = unsigned(data, at)
                address += step
            elif opcode == 3:
                step, at = signed(data, at)
                line += step
            elif opcode == 4:
                file, at = unsigned(data, at)
            elif opcode == 5:
                column, at = unsigned(data, at)
            elif opcode == 8:
                address += (255 - opcode_base) // line_range
            elif opcode == 9:
                (step,) = struct.unpack_from("<H", data, at)
                address, at = address + step, at + 2
            else:
                for _ in range(lengths[opcode - 1]):
                    _, at = unsigned(data, at)
        at = end


def mapped(offset, file_size, address, memory_size):
    """The part of the file that a segment shows, as `Segment-byte` in the x86 model's `Elf.antt` reads
    it: whole pages, so its neighbours in the file show around it, but for the zeros after its file
    size, if it has any."""
    if file_size == 0:
        return offset, offset
    start = address // PAGE * PAGE
    if file_size < memory_size:
        end = address + file_size
    else:
        end = (address + memory_size + PAGE - 1) // PAGE * PAGE
    return offset - (address - start), offset + (end - address)


def loaded(elf):
    """What each loaded segment shows of the file, from `mapped`."""
    for kind, offset, file_size, address, memory_size in elf.segments():
        if kind == PT_LOAD:
            yield (offset, file_size, address, memory_size), mapped(offset, file_size, address, memory_size)


def line_at(elf, address):
    data, _ = elf.section(".debug_line")
    found = list(rows(data))
    for row, after in zip(found, found[1:]):
        if not row[4] and row[0] <= address < after[0]:
            return f"{row[1]}:{row[2]}:{row[3]}"
    return None


def main(arguments):
    command, path = arguments[0], arguments[1]
    elf = Elf(path)
    if command == "loaded":
        for header, (low, high) in loaded(elf):
            part = elf.bytes[low:high]
            print(" ".join(f"{number:#x}" for number in (*header, low, len(part))), hashlib.sha256(part).hexdigest())
    elif command == "prefix":
        for _, (_, high) in loaded(elf):
            if high > elf.shoff:
                sys.exit(f"a segment shows the file up to {high:#x}, past the section headers")
        print(elf.shoff)
    elif command == "unloaded":
        shown = [part for _, part in loaded(elf)]
        found = {name: header for name, header in elf.sections() if name.startswith(".debug_")}
        if sorted(found) != sorted(DEBUG_SECTIONS):
            sys.exit(f"the debug sections are {sorted(found)}")
        for name, header in found.items():
            start, end = header["offset"], header["offset"] + header["size"]
            if header["flags"] & SHF_ALLOC or any(low < end and start < high for low, high in shown):
                sys.exit(f"{name} is loaded")
            print(name)
    elif command == "line":
        for name, address, _ in elf.functions():
            if name == arguments[2]:
                print(line_at(elf, address))
                return
        sys.exit(f"no function is named {arguments[2]}")
    elif command == "symbols":
        for name, address, _ in elf.functions():
            print(f"{address:#x} {name}")
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
