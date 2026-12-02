## RTL-Gym triage: PR "typo in the JALR opcode constant"

Golden reference: `main`. Each changed design is re-run against its hidden suite and checked for formal equivalence with the base.

### ❌ `rv32i_cpu`: **functional regression**: the change alters behavior

<details><summary>First failures</summary>

```
MISMATCH rand2000 x2 got=f2933bf7 exp=00000403
MISMATCH rand2000 x3 got=ca78927a exp=8f477000
MISMATCH rand2000 x4 got=da220d19 exp=00000000
MISMATCH rand2000 x5 got=00000002 exp=f27a372f
MISMATCH rand2000 x6 got=2393ff19 exp=00000000
MISMATCH rand2000 x7 got=665fb458 exp=000006d7
MISMATCH rand2000 x8 got=00000002 exp=fffff277
MISMATCH rand2000 x10 got=665fb45a exp=34d63972
```
</details>

**Verified fix** (passes every test and is proven equivalent to the base; 2 candidates tried):

*revert this change*, `rtl/decoder.sv` line 26
```diff
--- a/rtl/decoder.sv
+++ b/rtl/decoder.sv
@@ -24,5 +24,5 @@
         OP_AUIPC  = 7'b0010111,
         OP_JAL    = 7'b1101111,
-        OP_JALR   = 7'b1100110,
+        OP_JALR   = 7'b1100111,
         OP_BRANCH = 7'b1100011,
         OP_LOAD   = 7'b0000011,
```

If this behavior change is intended, update the base design and its spec.
