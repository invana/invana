---
"invana": minor
---

An admin can pick an S3 connection as storage, where Invana keeps its own files such as uploads (`GET` and `PUT /api/storage`, recorded as `storage_changed`). S3 connections have three new tools, Create files, Update files and Delete files (Modellers and Admins by default), and Read rows is now Read the data, which also reads a file whole. Every file call goes through the storage connection's own switches as the person acting. SQL tables and files can be read in full, a batch at a time. The `s3` kind no longer needs the `invana[s3]` extra: `boto3` is part of the engine.
