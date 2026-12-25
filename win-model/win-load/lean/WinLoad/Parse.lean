-- Copyright 2026 Open Rattle contributors
-- SPDX-License-Identifier: Apache-2.0
import WinLoad.Image

/-! Reads the `.exe` files that our linker writes, and refuses all others. The numbers and the names
in quotes are those of Microsoft's "PE Format" page. Every field that could make the loader do
something that the model does not describe has to hold the one value that is expected. -/

namespace WinLoad

inductive Reason where
  | tooShort
  /-- A header field has a value that our linker never writes. -/
  | header
  | sectionCount
  /-- A section may be written and executed. -/
  | writableCode
  /-- The flags are none of the three kinds that our linker writes. -/
  | sectionFlags
  | sectionSize
  | beyondFile
  /-- A section starts below or above the end of the one before it. -/
  | sectionPlace
  | imageSize
  | entryPoint
  | stackSize
  /-- A data directory that is not one of the four expected. -/
  | directory
  | relocations
  | imports
  | noImportName
  deriving DecidableEq, Repr

inductive Result (α : Type) where
  | accepted (x : α)
  | refused (why : Reason)
  deriving DecidableEq, Repr

def demand {α : Type} (holds : Bool) (why : Reason) (next : Result α) : Result α :=
  match holds with
  | true => next
  | false => .refused why

def andThen {α β : Type} (r : Result α) (next : α → Result β) : Result β :=
  match r with
  | .accepted x => next x
  | .refused why => .refused why

/-- A condition, and the reason to give if it does not hold. -/
structure Check where
  why : Reason
  holds : Bool

/-- The first condition that does not hold decides. -/
def demandAll {α : Type} : List Check → Result α → Result α
  | [], next => next
  | c :: rest, next => demand c.holds c.why (demandAll rest next)

/-! ## Headers -/

/-- `width` bytes at `start` hold `value`. -/
structure Field where
  start : Nat
  width : Nat
  value : Nat

/-- The fields with one value. The PE signature is at 0x80, so the COFF header is at 132, the
optional header at 152, its data directories at 264, and the section table at 392. -/
def fixed : List Field := [
  ⟨0, 2, 0x5A4D⟩, -- "MZ"
  ⟨60, 4, 128⟩, -- where the PE signature is
  ⟨128, 4, 0x4550⟩, -- "PE\0\0"
  ⟨132, 2, 0x8664⟩, -- Machine: AMD64
  ⟨148, 2, 240⟩, -- SizeOfOptionalHeader
  ⟨150, 2, 0x22⟩, -- EXECUTABLE_IMAGE, LARGE_ADDRESS_AWARE; not RELOCS_STRIPPED
  ⟨152, 2, 0x20B⟩, -- PE32+
  ⟨176, 8, 0x140000000⟩, -- ImageBase
  ⟨184, 4, 4096⟩, -- SectionAlignment
  ⟨188, 4, 4096⟩, -- FileAlignment
  ⟨192, 4, 6⟩, -- operating system 6.0
  ⟨200, 4, 6⟩, -- subsystem 6.0
  ⟨204, 4, 0⟩, -- Win32VersionValue
  ⟨212, 4, 4096⟩, -- SizeOfHeaders
  ⟨220, 2, 3⟩, -- Subsystem: console
  ⟨222, 2, 0x160⟩, -- HIGH_ENTROPY_VA, DYNAMIC_BASE, NX_COMPAT
  ⟨256, 4, 0⟩, -- LoaderFlags
  ⟨260, 4, 16⟩] -- NumberOfRvaAndSizes

def fieldHolds (file : File) (f : Field) : Bool := uint file.byte f.width f.start == f.value

/-- "Optional Header Data Directories": address and size of number `i`. -/
def directoryAt (file : File) (i : Nat) : Nat := uint file.byte 4 (264 + 8 * i)
def directorySize (file : File) (i : Nat) : Nat := uint file.byte 4 (268 + 8 * i)

/-- All directories but the import table (1), the relocations (5), the debug directory (6) and the
import address table (12). So there is no thread-local storage with callbacks, no load
configuration, no bound or delayed import, and no CLR. -/
def absent : List Nat := [0, 2, 3, 4, 7, 8, 9, 10, 11, 13, 14, 15]

def isAbsent (file : File) (i : Nat) : Bool := uint file.byte 8 (264 + 8 * i) == 0

/-! ## Sections -/

/-- "Section Table (Section Headers)": 40 bytes for each. -/
def readSections (file : File) : (count start : Nat) → List Section
  | 0, _ => []
  | count + 1, start =>
    { rva := uint file.byte 4 (start + 12)
      memory := uint file.byte 4 (start + 8)
      offset := uint file.byte 4 (start + 20)
      raw := uint file.byte 4 (start + 16)
      flags := uint file.byte 4 (start + 36) } :: readSections file count (start + 40)

def isWritableCode (s : Section) : Bool := mayWrite s && mayExecute s

/-- Code (0x60000020), constants (0x40000040) and variables (0xC0000040). -/
def hasKnownFlags (s : Section) : Bool :=
  s.flags == 0x60000020 || s.flags == 0x40000040 || s.flags == 0xC0000040

def isPaged (s : Section) : Bool := 0 < s.memory && s.offset % 4096 == 0 && s.raw % 4096 == 0

/-- The file holds the section's bytes, behind the page of headers. -/
def isInFile (file : File) (s : Section) : Bool := 4096 ≤ s.offset && s.offset + s.raw ≤ file.size

/-- "The VAs for sections must be ... in ascending order and adjacent": each starts where the one
before it ends, rounded up to a page. -/
def adjacent (start : Nat) : List Section → Bool
  | [] => true
  | s :: rest => s.rva == start && adjacent (start + roundUp 4096 s.memory) rest

def endOf (start : Nat) : List Section → Nat
  | [] => start
  | s :: rest => endOf (start + roundUp 4096 s.memory) rest

/-- The address is in the part of a section with code that the file holds. -/
def isCode (sections : List Section) (a : Nat) : Bool :=
  match sectionAt sections a with
  | none => false
  | some s => mayExecute s && a - s.rva < s.raw

/-! ## Imports -/

/-- The byte at an address, if a section has it. -/
def imageByte (file : File) (sections : List Section) (a : Nat) : Option Nat :=
  match sectionAt sections a with
  | none => none
  | some s => some (sectionByte file s (a - s.rva))

/-- As `imageByte`, but not in the import address table, which the loader overwrites. -/
def outsideTable (table size : Nat) (byte : Nat → Option Nat) (a : Nat) : Option Nat :=
  if within table size a then none else byte a

/-- The number in `width` bytes, if all of them are there. -/
def number (byte : Nat → Option Nat) : (width start : Nat) → Option Nat
  | 0, _ => some 0
  | width + 1, start =>
    match byte start with
    | none => none
    | some b =>
      match number byte width (start + 1) with
      | none => none
      | some rest => some (b + 256 * rest)

def isNumber (byte : Nat → Option Nat) (width start value : Nat) : Bool :=
  match number byte width start with
  | none => false
  | some n => n == value

def need : Option Nat → Result Nat
  | none => .refused .imports
  | some n => .accepted n

/-- The bytes up to the first zero, of which there must be one after at most `fuel` others. -/
def text (byte : Nat → Option Nat) : (fuel start : Nat) → Result (List Nat)
  | 0, _ => .refused .imports
  | fuel + 1, start =>
    match byte start with
    | none => .refused .imports
    | some 0 => .accepted []
    | some (b + 1) => andThen (text byte fuel (start + 1)) fun rest => .accepted ((b + 1) :: rest)

def name (byte : Nat → Option Nat) (start : Nat) : Result (List Nat) :=
  andThen (text byte 1024 start) fun found =>
    demand (0 < found.length) .noImportName (.accepted found)

/-- "Import Lookup Table" and "Import Address Table": 64-bit entries, equal in both before the image
is loaded, up to a zero. Bit 63 is 0 (import by name), and the entry is the address of a hint of
two bytes and the name. `all` reads the image, and `byte` all of it but the address table. -/
def readSlots (all byte : Nat → Option Nat) (dll : List Nat) :
    (fuel lookup slot : Nat) → Result (List Slot)
  | 0, _, _ => .refused .imports
  | fuel + 1, lookup, slot =>
    andThen (need (number byte 8 lookup)) fun entry =>
      demand (isNumber all 8 slot entry) .imports <|
        if entry = 0 then .accepted []
        else demand (entry < 0x80000000) .imports <|
          andThen (name byte (entry + 2)) fun function =>
            andThen (readSlots all byte dll fuel (lookup + 8) (slot + 8)) fun rest =>
              .accepted ({ rva := slot, dll, function } :: rest)

/-- "Import Directory Table": 20 bytes for each DLL, and a last entry of zeros. The parts of the
address table lie one after the other, from `slot` to `stop`. -/
def readDlls (all byte : Nat → Option Nat) : (count start slot stop : Nat) → Result (List Slot)
  | 0, start, slot, stop =>
    demand (isNumber byte 20 start 0 && slot == stop) .imports (.accepted [])
  | count + 1, start, slot, stop =>
    demand (isNumber byte 8 (start + 4) 0 && isNumber byte 4 (start + 16) slot) .imports <|
      andThen (need (number byte 4 start)) fun lookup =>
        andThen (need (number byte 4 (start + 12))) fun nameAt =>
          andThen (name byte nameAt) fun dll =>
            andThen (readSlots all byte dll ((stop - slot) / 8) lookup slot) fun slots =>
              andThen (readDlls all byte count (start + 20) (slot + 8 * (slots.length + 1)) stop)
                fun rest => .accepted (slots ++ rest)

/-! ## The file -/

/-- The block that says that nothing has to be relocated: page 0, size 12, and two entries of type
IMAGE_REL_BASED_ABSOLUTE, which "is skipped". -/
def noRelocations (byte : Nat → Option Nat) (file : File) : Bool :=
  directorySize file 5 == 12 && isNumber byte 12 (directoryAt file 5) 0xC00000000

/-- One entry, of type IMAGE_DEBUG_TYPE_REPRO (16). The loader does not need it. -/
def hasBuildId (byte : Nat → Option Nat) (file : File) : Bool :=
  directorySize file 6 == 28 && isNumber byte 4 (directoryAt file 6 + 12) 16

/-- SizeOfStackReserve in steps of 64 KiB, so that Windows need not round it, and
SizeOfStackCommit. -/
def isStack (reserve commit : Nat) : Bool :=
  reserve % 65536 == 0 && commit % 4096 == 0 && 0 < commit && commit ≤ reserve
    && reserve < 0x80000000

def isInTable (image : Image) (slot : Slot) : Bool :=
  inTable image slot.rva && inTable image (slot.rva + 7)

/-- The image that the headers describe. -/
def imageOf (file : File) (sections : List Section) (slots : List Slot) : Image where
  entry := uint file.byte 4 168
  size := uint file.byte 4 208
  stackReserve := uint file.byte 8 224
  stackCommit := uint file.byte 8 232
  sections := sections
  tableAt := directoryAt file 12
  tableSize := directorySize file 12
  slots := slots

/-- What has to hold before the imports are read. -/
def imageChecks (file : File) (sections : List Section) : List Check :=
  let byte := outsideTable (directoryAt file 12) (directorySize file 12) (imageByte file sections)
  [ ⟨.writableCode, every (fun s => !isWritableCode s) sections⟩,
    ⟨.sectionFlags, every hasKnownFlags sections⟩,
    ⟨.sectionSize, every isPaged sections⟩,
    ⟨.beyondFile, every (isInFile file) sections⟩,
    ⟨.sectionPlace, adjacent 4096 sections⟩,
    ⟨.imageSize, uint file.byte 4 208 == endOf 4096 sections
      && uint file.byte 4 208 < 0x80000000⟩,
    ⟨.entryPoint, isCode sections (uint file.byte 4 168)⟩,
    ⟨.stackSize, isStack (uint file.byte 8 224) (uint file.byte 8 232)⟩,
    ⟨.directory, every (isAbsent file) absent && hasBuildId byte file⟩,
    ⟨.relocations, noRelocations byte file⟩,
    ⟨.imports, directorySize file 1 == 20 * (directorySize file 1 / 20 - 1 + 1)⟩ ]

def readImage (file : File) (sections : List Section) : Result Image :=
  let table := directoryAt file 12
  let tableSize := directorySize file 12
  let all := imageByte file sections
  demandAll (imageChecks file sections) <|
    andThen (readDlls all (outsideTable table tableSize all) (directorySize file 1 / 20 - 1)
        (directoryAt file 1) table (table + tableSize)) fun slots =>
      demand (every (isInTable (imageOf file sections slots)) slots) .imports
        (.accepted (imageOf file sections slots))

/-- The section table fits in the page of headers. -/
def parse (file : File) : Result Image :=
  let count := uint file.byte 2 134
  demandAll
    [ ⟨.tooShort, 4096 ≤ file.size⟩,
      ⟨.header, every (fieldHolds file) fixed⟩,
      ⟨.sectionCount, 0 < count && count ≤ 92⟩ ]
    (readImage file (readSections file count 392))

end WinLoad
