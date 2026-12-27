# Test runner

```sh
.omp/skills/verify-honey/scripts/verify.py tests
```

## Interpretation

- Production commands exclude `.test.hon` files. Running the project application does not prove its test command.
- Test labels are on stderr, not stdout.
- The intentionally failing assertion is part of a successful journey. Do not suppress it or treat its nonzero status as a helper failure.
