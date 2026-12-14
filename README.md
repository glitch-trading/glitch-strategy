# glitch-strategy

Demo Python strategies and a loader for the glitch dashboard. See the [strategy repository guide](https://github.com/glitch-trading/glitch-docs/blob/main/guide/strategies/strategy-repo.md).

Check the source that the loader prepares for upload:

```sh
python3 load.py --dry-run
```

This checks source size, syntax, imports, and trigger and risk placement locally. Sandbox execution and market readiness require a compatible runtime.

`strategies/_context.pyi` is a type stub only; there is no importable `_context` module, and `load.py` strips the import before upload.
