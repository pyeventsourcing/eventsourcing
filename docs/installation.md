# Installation

`eventsourcing` v10 requires **Python 3.12 or later**.

## Base installation

Install the core package with `pip`, `uv`, or `poetry`:

```bash
pip install eventsourcing
```

```bash
uv add eventsourcing
```

```bash
poetry add eventsourcing
```

The base installation includes:

* Standard-library `dataclasses` modeling (`eventsourcing.dataclasses`)
* In-memory storage (`eventsourcing.popo`) and SQLite stream storage (`eventsourcing.sqlite`)
* `zlib` payload compression (`eventsourcing.compressor.ZlibCompressor`)

## Optional extras

Install extras for your modeling library, storage backend, and encryption setup:

| Feature | Extra | Module |
| --- | --- | --- |
| Pydantic modeling | `eventsourcing[pydantic]` | `eventsourcing.pydantic` |
| msgspec modeling | `eventsourcing[msgspec]` | `eventsourcing.msgspec` |
| PostgreSQL storage | `eventsourcing[postgres]` | `eventsourcing.postgres` |
| UmaDB storage | `eventsourcing[umadb]` | `eventsourcing_umadb` |
| AES-GCM encryption (recommended) | `eventsourcing[cryptography]` | `eventsourcing.cryptography` |
| AES-GCM encryption (PyCryptodome) | `eventsourcing[crypto]` | `eventsourcing.cipher` |

Combine extras as needed—for example, Pydantic with PostgreSQL and AES-GCM encryption:

```bash
pip install "eventsourcing[pydantic,postgres,cryptography]"
```

Or msgspec with UmaDB:

```bash
pip install "eventsourcing[msgspec,umadb]"
```

## Verifying the installation

```bash
python -c "from importlib.metadata import version; print(version('eventsourcing'))"
```

## Next steps

* New to `eventsourcing` v10? Start with [Part 1: Project Setup and Modeling Decisions](tutorials/part1.md).
* Familiar with `eventsourcing` v9? Checkout [Migrating from v9 to v10](howto/migrating_from_v9.md).
* Configuring encryption and compression? See [How to Configure Encryption and Compression](howto/encryption_and_compression.md).
