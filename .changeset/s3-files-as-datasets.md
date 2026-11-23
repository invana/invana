---
"invana": minor
---

S3 buckets, and S3-compatible stores such as MinIO, can be connected with the new built-in `s3` connector kind, under a new **Files** category. Install the `invana[s3]` extra to use it. A connection takes a bucket, an optional prefix, region and endpoint URL, and an access key pair; the keys are required, so a connection never uses the engine host's own AWS identity.

The `.csv`, `.json` and `.jsonl` files under the prefix are read as datasets: each file's fields come from its first rows, and its rows are read from at most 1 MB of the file. A `.json` file over 1 MB is refused, as JSON cannot be read in part. At most 1,000 files are listed. A Files connection's Overview shows how many files it holds and their total size, and its Usage counts reads **By dataset**. In Studio the tab is called **Files**.
