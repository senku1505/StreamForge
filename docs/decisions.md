# Decisions

## Hard problems and trade-offs

**Encoding two sizes without decoding twice.** One FFmpeg run splits the video with `filter_complex` and writes both outputs. The cost is that progress cannot be reported per size.

**iPhone videos with extra tracks.** Only the first audio track is mapped (`0:a:0?`), which skips data tracks FFmpeg cannot decode. Other audio tracks are dropped. The `?` lets silent videos through.

**Speed over file size.** The preset is `ultrafast` with CRF 23. Encoding is quicker but segments are larger than with a slower preset.

**Surviving restarts without a database server.** SQLite is lost when the container is rebuilt, so each video writes `metadata.json` to the bucket and `sync_s3` rebuilds rows from it. It restores title, owner, password hash and technical metadata, but not email or upload date.

**Bounded storage.** Local mode deletes the two oldest videos, whoever owns them, when `media/` passes 5 GB. S3 mode wipes everything after 10 days, checked at startup.

## Known limits

- The secret key is in the repository, so anyone can sign a valid token for any user.
- `DEBUG` is always on.
- `metadata.json` in the bucket holds password hashes.
- Update accepts any model field from the owner, not only `title`.
- Both sizes are produced even when the source is smaller, and the master playlist always states 1920x1080 and 1280x720.
- There are no tests.

## What to improve next

1. Read the secret key and `DEBUG` from the environment, and change the key.
2. Stop writing password hashes to the bucket; keep the database on persistent storage.
3. Limit updates to `title`.
4. Add `packaging` to `requirements.txt`.
5. Skip renditions larger than the source.
6. Add tests for auth, ownership and the processing task.
