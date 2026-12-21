-- Copyright 2026 Open Rattle contributors
-- SPDX-License-Identifier: Apache-2.0
import WinUser.Step

/-! `win-trace FILE` reads the calls that a real process made (`../trace/record.py` writes them) and
follows them in the model. It ends with 0 if the model allows all of them.

Each line is one event, with its words split by single spaces:

    start THREAD NAME ARG...    ARG is a number, null, bytes:HEX, room:SIZE or cell:HEX
    finish THREAD RESULT [INDEX:HEX]... [behind:HEX]
    begin THREAD PARENT         PARENT is - once its CreateThread has returned
    leave THREAD

`HEX` has two digits for each byte, or is `00*COUNT` for that many zeros. A line that starts with `#` is a comment. -/

open WinUser

/-- Each function under its name. A name that is missing here can't be read from a trace. -/
def names : List (String × Api) :=
  [.TerminateProcess, .GetStdHandle, .WriteFile, .VirtualAlloc, .VirtualFree, .SetErrorMode,
    .CreateThread, .CloseHandle, .SwitchToThread, .GetLastError, .WaitOnAddress,
    .WakeByAddressSingle, .WakeByAddressAll, .ExitProcess, .GetCurrentProcess, .GetCurrentProcessId,
    .SetLastError, .GetModuleFileNameW, .GetCommandLineW, .GetEnvironmentStringsW,
    .FreeEnvironmentStringsW, .Sleep, .WaitForSingleObject, .GetHandleInformation,
    .SetHandleInformation, .GetActiveProcessorCount, .GetProcessAffinityMask, .CompareStringOrdinal,
    .QueryPerformanceCounter, .QueryPerformanceFrequency, .GetSystemTimePreciseAsFileTime,
    .CreateWaitableTimerExW, .SetWaitableTimerEx, .GetConsoleMode, .WriteConsoleW, .ReadConsoleW,
    .GetFileType, .CreateFileW, .ReOpenFile, .ReadFile, .FlushFileBuffers, .SetFilePointerEx,
    .GetFileSizeEx, .GetFileInformationByHandle, .GetFileInformationByHandleEx,
    .SetFileInformationByHandle, .GetFileAttributesW, .SetFileAttributesW, .SetFileTime, .LockFileEx,
    .UnlockFileEx, .CreateDirectoryW, .MoveFileExW, .CreateHardLinkW, .CreateSymbolicLinkW,
    .DeviceIoControl, .GetCurrentDirectoryW, .SetCurrentDirectoryW, .GetFullPathNameW,
    .GetFinalPathNameByHandleW, .GetTempPathW, .GetSystemDirectoryW, .CreatePipe, .DuplicateHandle,
    .WSAStartup, .WSACleanup, .WSAGetLastError, .WSASocketW, .closesocket, .bind, .listen, .accept,
    .connect, .shutdown, .send, .recv, .sendto, .recvfrom, .getsockname, .getpeername, .setsockopt,
    .getsockopt, .ioctlsocket, .WSAIoctl, .WSAPoll, .GetNetworkParams, .GetAdaptersAddresses,
    .ProcessPrng].map fun api => (((reprStr api).splitOn ".").getLast!, api)

def digit (c : Char) : Option Nat :=
  if c.isDigit then some (c.toNat - '0'.toNat)
  else if 'a' ≤ c && c ≤ 'f' then some (c.toNat - 'a'.toNat + 10) else none

def hex (text : String) : Option (List Nat) :=
  if text.startsWith "00*" then (text.drop 3).toNat?.map (List.replicate · 0) else
  let rec go : List Char → Array Nat → Option (List Nat)
    | [], done => some done.toList
    | a :: b :: rest, done => do go rest (done.push (16 * (← digit a) + (← digit b)))
    | _, _ => none
  go text.toList #[]

def readArg (word : String) : Option Arg :=
  match word.splitOn ":" with
  | ["null"] => some .null
  | ["bytes", h] => (hex h).map .bytes
  | ["cell", h] => (hex h).map .cell
  | ["room", n] => n.toNat?.map .room
  | [n] => n.toNat?.map .num
  | _ => none

def readReply : List String → Option Reply
  | [] => none
  | result :: rest => do
    let mut reply : Reply := { result := ← result.toNat? }
    for word in rest do
      match word.splitOn ":" with
      | ["behind", h] => reply := { reply with behind := ← hex h }
      | [index, h] => reply := { reply with outputs := reply.outputs ++ [(← index.toNat?, ← hex h)] }
      | _ => none
    return reply

def readEvent (line : String) : Option Event :=
  match line.splitOn " " with
  | "start" :: thread :: name :: args => do
    return .start (← thread.toNat?) (← names.lookup name) (← args.mapM readArg)
  | "finish" :: thread :: reply => do return .finish (← thread.toNat?) (← readReply reply)
  | ["begin", thread, "-"] => do return .begin (← thread.toNat?) none
  | ["begin", thread, parent] => do return .begin (← thread.toNat?) (some (← parent.toNat?))
  | ["leave", thread] => do return .leave (← thread.toNat?)
  | _ => none

def main (args : List String) : IO UInt32 := do
  if args == ["--names"] then
    for (name, api) in names do IO.println s!"{((reprStr (row api).dll).splitOn ".").getLast!} {name}"
    return 0
  let [file] := args | IO.eprintln "usage: win-trace FILE, or win-trace --names"; return 2
  let mut state := State.initial
  let mut seen : List String := []
  let mut number := 0
  let mut events := 0
  for line in ← IO.FS.lines file do
    number := number + 1
    let line := line.trimAsciiEnd.toString
    if line.isEmpty || line.startsWith "#" then continue
    let some event := readEvent line | IO.eprintln s!"{file}:{number}: can't read: {line.take 200}"; return 2
    if let .start _ api _ := event then
      let name := ((reprStr api).splitOn ".").getLast!
      unless seen.contains name do seen := name :: seen
    match step state event with
    | .next s => state := s
    | .undefined why =>
      IO.println s!"{file}:{number}: not covered ({reprStr why}): {line.take 300}"; return 1
    | .impossible why =>
      IO.println s!"{file}:{number}: not allowed ({reprStr why}): {line.take 300}"; return 1
    events := events + 1
  IO.println s!"{file}: the model allows all {events} events, with calls of {seen.length} of the {names.length} functions"
  return 0
