## RTL-Gym triage: PR "save a cycle of latency by dropping the synchronizer's meta stage"

Golden reference: `main`. Each changed design is re-run against its hidden suite and checked for formal equivalence with the base.

### ❌ `async_fifo`: **clock-domain-crossing violation**: simulation passes (it has no metastability), but a crossing no longer goes through a 2-flop synchronizer

<details><summary>First failures</summary>

```
CDC: u_sync_rptr.meta_dbg[0]: crossing has only one synchronizer flop; u_sync_rptr.meta_dbg[1]: crossing has only one synchronizer flop; u_sync_rptr.meta_dbg[2]: crossing has only one synchronizer flop; u_sync_rptr.meta_dbg[3]: crossing has only one synchronizer flop; u_sync_rptr.meta_dbg[4]: crossing has only one synchronizer flop; w2r_sync_meta_dbg[0]: crossing has only one synchronizer flop; w2r_sync_meta_dbg[1]: crossing has only one synchronizer flop; w2r_sync_meta_dbg[2]: crossing has only one synchronizer flop; w2r_sync_meta_dbg[3]: crossing has only one synchronizer flop; w2r_sync_meta_dbg[
```
</details>

**Verified fix** (passes every test and is proven equivalent to the base; 1 candidates tried):

*revert this change*, `rtl/sync_2ff.sv` line 20
```diff
--- a/rtl/sync_2ff.sv
+++ b/rtl/sync_2ff.sv
@@ -18,5 +18,5 @@
         end else begin
             meta <= d;
-            q    <= d;
+            q    <= meta;
         end
     end
```

If this behavior change is intended, update the base design and its spec.
