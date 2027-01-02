# FLAC in Blood: `bbflac`

## Commands

```
bbflac encode IN.wav [--level 0..8] [--no-md5] [--threads N] -o OUT.flac     # level 5 without the option
bbflac decode IN.flac [--no-tags] [--threads N] -o OUT.wav
```

`encode` takes WAV, RF64 and BW64 files with whole numbers of 8, 16, 24 or 32 bits, 1 to 8 channels, and any rate up to 1,048,575 Hz. The file gets a seek table with a point every ten seconds, the MD5 of the sound, the texts of the WAV file as tags, and 8 KB of free room for more tags. `decode` takes FLAC files with 4 to 32 bits and checks both checksums of every frame, the length, and the MD5; `--no-tags` leaves out the texts. The exit status is 0, or 1 with a message, or 2 for no arguments. A failed run leaves no output file. What is not carried over is named on standard error, one line for each thing.

## Limitations

- Files whose rate, channels or depth change in the middle (four files of the IETF's "uncommon" group). The message says what changes and where.
- Files without the mark `fLaC` and the first block, as they come out of a radio stream (two files of that group), and Ogg FLAC.
- Files that break a rule of the format: a first block that is missing or not in first place, a wrong depth, number of channels or length in it, frames of 65,536 samples, a length of a block that leads nowhere (seven of the eleven files of the "faulty" group). `flac` takes three of these seven. The other four files of that group are decoded: a wrong longest frame, a wrong largest block, frames of one sample, and damaged tags.
- A file with any wrong checksum. There is no way to save what is left of a damaged file; `flac -F` does that.
- WAV files with floating point numbers, or compressed ones. Input or output through a pipe.

## What is lost

- From WAV: chunks other than the sound, its format and the common texts. They are named.
- To WAV: tags without a place in a WAV file, pictures, cue sheets, and other blocks. They are named.
- A WAV file that says that only 20 of its 24 bits are used becomes a FLAC file with 24 bits. The sound is the same and the file not larger, because the empty bits are left out, but the "20" is gone.
