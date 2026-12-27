# C binding generation

```sh
.omp/skills/verify-honey/scripts/verify.py bindings
```

## Interpretation

- `--all` and `--symbol` are mutually exclusive. `--all` can succeed while reporting unsupported omissions; an explicit unsupported symbol must fail.
- Read omission diagnostics even on success.
- `translate-c` does not install or link libraries and creates no C bridges.
- Do not regenerate into the checkout's own `ffi/` tree.
- Do not remove a local edit to make refusal verification pass.
