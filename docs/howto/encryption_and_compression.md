# How to Configure Encryption and Compression

`eventsourcing` can compress and encrypt event payloads transparently before writing them to storage, and decrypt and decompress them on read. Both features are configured through environment variables and work identically for `DcbApplication` and `AggregatesApplication`.

## Enabling compression

To compress stored event payloads with Python's standard `zlib` library, set `COMPRESSOR_TOPIC` to `eventsourcing.compressor:ZlibCompressor`:

```python
from eventsourcing.pydantic import DcbApplication

app = DcbApplication(
    env={
        "COMPRESSOR_TOPIC": "eventsourcing.compressor:ZlibCompressor",
    }
)
```

You can also set `COMPRESSOR_TOPIC` as an operating system environment variable instead of passing `env`.

## Enabling encryption

Event payloads can be encrypted at rest using AES-GCM. Two cipher implementations are included:

* `eventsourcing.cryptography:AESCipher` — uses the `cryptography` package (recommended)
* `eventsourcing.cipher:AESCipher` — uses the `pycryptodome` package

First, install the corresponding extra (for example, `pip install "eventsourcing[cryptography]"`), then generate a base64-encoded AES key of 16, 24, or 32 bytes (128-, 192-, or 256-bit):

```python
from eventsourcing.cryptography import AESCipher

key = AESCipher.create_key(num_bytes=32)
```

Store the generated key securely (for example, in your secrets manager or deployment environment) and configure `CIPHER_TOPIC` and `CIPHER_KEY`:

```python
from eventsourcing.pydantic import DcbApplication

app = DcbApplication(
    env={
        "CIPHER_TOPIC": "eventsourcing.cryptography:AESCipher",
        "CIPHER_KEY": key,
    }
)
```

If you prefer `pycryptodome`, set `CIPHER_TOPIC` to `"eventsourcing.cipher:AESCipher"` and generate the key with `eventsourcing.cipher.AESCipher.create_key(32)`.

## Using compression and encryption together

You can enable both at the same time:

```python
app = DcbApplication(
    env={
        "COMPRESSOR_TOPIC": "eventsourcing.compressor:ZlibCompressor",
        "CIPHER_TOPIC": "eventsourcing.cryptography:AESCipher",
        "CIPHER_KEY": key,
    }
)
```

The mapper always **compresses before encrypting** on write, and **decrypts before decompressing** on read, because encrypted ciphertext is incompressible.

## Per-application keys

Because `Environment` resolves context-prefixed variables before unprefixed ones, you can give different applications separate keys in the same process by prefixing the variable name with the application's upper-case context name:

```bash
ORDERS_CIPHER_KEY="..."
BILLING_CIPHER_KEY="..."
CIPHER_TOPIC="eventsourcing.cryptography:AESCipher"
```

## Custom compressors and ciphers

To use a different algorithm (such as `zstd`, `lz4`, or a KMS-backed cipher):

1. Subclass `eventsourcing.persistence.common.AbstractCompressor` (implementing `compress` and `decompress`) or `eventsourcing.persistence.common.AbstractCipher` (implementing `__init__`, `encrypt`, and `decrypt`).
2. Point `COMPRESSOR_TOPIC` or `CIPHER_TOPIC` to your class using `"module.path:ClassName"` format.

See the [Security reference](../reference/security.md) for the built-in classes and methods.
