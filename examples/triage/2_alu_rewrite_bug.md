## RTL-Gym triage: PR "rewrite SLT without a signed compare; the sign test is inverted"

Golden reference: `main`. Each changed design is re-run against its hidden suite and checked for formal equivalence with the base.

### ❌ `alu`: **functional regression**: the change alters behavior

<details><summary>First failures</summary>

```
MISMATCH vec=16 alu_op=5 a=00000003 b=00000005 | got result=00000000 zero=1 | exp result=00000001 zero=0
MISMATCH vec=17 alu_op=5 a=f0f0f0f0 b=00000004 | got result=00000000 zero=1 | exp result=00000001 zero=0
```
</details>

**Verified fix** (passes every test and is proven equivalent to the base; 17 candidates tried):

*edit (rel_swap: == -> !=)*, `rtl/alu.sv` line 39
```diff
--- a/rtl/alu.sv
+++ b/rtl/alu.sv
@@ -37,5 +37,5 @@
             ALU_OR:   result = a | b;
             ALU_XOR:  result = a ^ b;
-            ALU_SLT:  result = {{(WIDTH-1){1'b0}}, ((a[WIDTH-1] == b[WIDTH-1]) ? a[WIDTH-1] : (a < b))};
+            ALU_SLT:  result = {{(WIDTH-1){1'b0}}, ((a[WIDTH-1] != b[WIDTH-1]) ? a[WIDTH-1] : (a < b))};
             ALU_SLTU: result = {{(WIDTH-1){1'b0}}, (a < b)};
             ALU_SLL:  result = a << sh_amt;
```

*revert hunk*, `rtl/alu.sv` line 39
```diff
--- a/rtl/alu.sv
+++ b/rtl/alu.sv
@@ -37,5 +37,5 @@
             ALU_OR:   result = a | b;
             ALU_XOR:  result = a ^ b;
-            ALU_SLT:  result = {{(WIDTH-1){1'b0}}, ((a[WIDTH-1] == b[WIDTH-1]) ? a[WIDTH-1] : (a < b))};
+            ALU_SLT:  result = {{(WIDTH-1){1'b0}}, ($signed(a) < $signed(b))};
             ALU_SLTU: result = {{(WIDTH-1){1'b0}}, (a < b)};
             ALU_SLL:  result = a << sh_amt;
```

If this behavior change is intended, update the base design and its spec.
