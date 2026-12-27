# Native builds and LLVM output

```sh
.omp/skills/verify-honey/scripts/verify.py native
```

## Interpretation

- Do not substitute Linux, another target, or the interpreter.
- Debug/release select optimization, not safety checks or debugger metadata.
- Status `120` is intentional, not a shell failure to suppress.
