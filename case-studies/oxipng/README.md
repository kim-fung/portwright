# OxiPNG: a Windows path correction

The locked Rust release build worked on Arm64. After a Windows literal-path fix, all 296 tests passed and two sample images retained their decoded pixels. The patch adds Windows Arm64 to build and release matrices; the hosted jobs were not run in this experiment.

[Recorded evidence and revision](evidence.json) · [Local patch](source.patch)
