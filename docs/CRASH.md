# What is on the disk after a power cut

A Rattle contract speaks of the system calls that a program makes. It doesn't say what stays on the disk if the power fails. `rattle/logic/linux/disk` is a model of that, for files and folders on Linux. This page says what the model assumes, what is proved in it, and what is only tested.

No contract, verdict or theorem of the compiler uses the model. The programs in it are transcripts: their calls were written out by hand from the Rust in `stack/`. So these are proofs about the transcripts, and not about the Rust source.

## The model

A file has the bytes that the last `fsync` left, and each content that it has had since. A crash leaves some mix of those. A folder has the names that the last `fsync` left, and the changes of names since. A crash keeps some of those changes. What a crash may do is open, except for these seven rules.

| Rule | What it says | Source |
|---|---|---|
| A1 | A file's size after a crash lies between sizes that it had since the last `fsync`. | [ext4], "Data Mode"; [XFS size]; [Bornholt] for the sizes in between |
| A2 | Each byte is one that the file had in that place since then, or zero past the end of a version. | [Bornholt] saw such zeros on ext4; [Pillai], table 1, for tears and order |
| A3 | The changes of names that one call makes stay all or not at all, so a rename is never half done. | [Pillai], section 2.2.1, which observed it; [XFS log], section 1.9.3 |
| A4 | No name changes unless a call asked for it. | [ext4], on `commit=` |
| A5 | After an `fsync` of a file that succeeds, a crash leaves the content of that time. | [fsync] |
| A6 | After an `fsync` of a folder that succeeds, a crash leaves the names of that time. | [fsync] |
| A7 | A new file whose name stays is there, and starts empty. | [XFS log], sections 1.4 and 1.9.3; for ext4, inferred from "Data Mode" in [ext4] |

A3 and A7 are the weakest. For A3 the study found no exception, but no manual promises it. For A7 on ext4 no source says it outright.

These would be wrong to rely on, and the model doesn't have them: that a rename flushes the file ([Ts'o]: "it never was a guarantee"), that an `fsync` of a file keeps its name, and that writes reach the disk in order.

The model doesn't cover:

- ext4 with `data=writeback`, where old blocks may show up in a file;
- file systems other than ext4 and xfs on a local disk;
- a disk that says that a flush is done when it isn't;
- a `write` or an `fsync` that fails (the model has no answer then, so nothing is claimed);
- a rename from one folder to another, a file with two names, a file written by two programs;
- bytes that go bad later.

## What is proved

Each row names its theorem, below `rattle/logic/linux/disk`.

| Row | Claim | Theorem | Rules |
|---|---|---|---|
| P1 | Write a new file, flush it, rename it over the old one, flush the folder: after a crash at any point the name has its old bytes or all of the new ones. | `replace_is_old_or_new` in `src/Replace.antt` | A1 to A5, A7 |
| P2 | Once those calls have returned, the new bytes are there after any later crash. | `replace_is_durable` and `holds_after_a_crash` in `src/Replace.antt` | A1 to A7 |
| P3 | A crash during an `fsync` leaves nothing that a crash before it couldn't. | `flushing_a_file_allows_no_more` and `flushing_a_folder_allows_no_more` in `src/Lemmas.antt` | |
| P4 | The calls of a trace, with any number of short writes, ask the disk for just the steps of P1. | `replace_asks` in `calls/src/Program.antt` | |
| P5 | `Database::save` in `stack/db`: after a crash at any point, `open` gives the old tables or the new ones, and the new ones once all the calls have returned. | `save_is_safe` and `keeps_opens` in `programs/src/Store.antt` | A1 to A7 |
| P6 | A `save` that stops at a write keeps the old tables. | `a_failed_save_keeps_the_old` in `programs/src/Store.antt` | A1 to A5, A7 |
| P7 | `append` in `stack/jobs`: after a crash at any point the synced bytes are whole. Behind them is at most the record on its way, with each byte its own or zero. Once `append` has returned, the record is synced. | `append_is_safe` in `programs/src/Log.antt` | A1 to A5 |
| P8 | When `open` cuts the file back to the synced bytes, just those stay, and a crash during the cut does no harm. | `cut_is_safe` in `programs/src/Log.antt` | A1 to A5 |
| P9 | `compact` is old or new, and new once it has returned. | `compact_is_old_or_new` in `programs/src/Log.antt` | A1 to A7 |

P5 has premises beyond the rules. The folder is opened and its `fsync` succeeds. `decode` undoes `encode`, which the crate tests. And the partial file isn't the database's own file under another name.

P7 to P9 are about bytes. What `open` makes of a torn record isn't claimed here.

## What is only tested

| Row | What | Where |
|---|---|---|
| T1 | A process killed at 24 points while it commits: its tables are then the last ones that it reported, or those with one more row. | `stack/db/src/crash_tests.rs` |
| T2 | A process killed at 24 points while it adds jobs and compacts: no job that it reported is lost. | `a_kill_loses_no_job_that_was_added` in `stack/jobs/src/durable_tests.rs` |
| T3 | A log cut at any byte of its last record, or with zeros behind it, opens with the records before. | `a_torn_last_record_is_dropped_at_every_truncation` and `a_long_tail_of_zeros_is_cut_off` in `stack/jobs/src/durable_tests.rs` |
| T4 | Each rule is needed, and a model in which every write lasts at once is refused. So are programs with a flush left out or in the wrong place. | `tests/planted.py` |

A killed process isn't a power cut: the system keeps what was written, flushed or not. T1 and T2 test the order of the calls, and not the disk. No test here cuts the power, or replays what a real file system wrote.

## To check it

From the repository, with `antt` in `PATH` and the bootstrap's `build/call-table` in place (`calls` and `programs` need it):

```
antt check --no-cache rattle/logic/linux/disk/programs/src
python3 rattle/logic/linux/disk/tests/planted.py model
stack/test.sh db jobs
```

Bazel checks the libraries too: `bazel test //logic/linux/disk/...` in `rattle/`.

[fsync]: https://man7.org/linux/man-pages/man2/fsync.2.html
[ext4]: https://docs.kernel.org/admin-guide/ext4.html
[XFS log]: https://kernel.org/doc/html/latest/filesystems/xfs/xfs-delayed-logging-design.html
[XFS size]: http://www.mail-archive.com/git-commits-head@vger.kernel.org/msg12249.html
[Pillai]: https://files.usenix.org/s3fs-public/cdn/osdi14-paper-pillai.pdf
[Bornholt]: https://doi.org/10.1145/2954680.2872406
[Ts'o]: https://lists.openwall.net/linux-kernel/2022/09/01/1102
