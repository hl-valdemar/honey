# Standalone projects

```sh
.omp/skills/verify-honey/scripts/verify.py projects
```

## Interpretation

- The generated deployment minimum is the host macOS version, not a hardcoded `11.0`. Inspect `project-build.hon`.
- Vendored libraries belong to the project. Builds must not refresh them. Do not replace preservation proof with a successful build alone.
