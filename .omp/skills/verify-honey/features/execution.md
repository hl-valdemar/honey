# Interpreter execution

```sh
.omp/skills/verify-honey/scripts/verify.py execution
```

## Interpretation

- Status `120` is intentional, not a shell failure to suppress.
- File input selects only that file; directory input loads the package. Proof of one does not cover the other.
- Mode flags affect compiled prerequisites, not interpreter semantics.
- Foreign C calls, including system IO, still require native execution.
- Source diagnostics/traps override program status with `1`; usage/infrastructure failures return `2`.
