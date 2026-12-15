# sky130hd platform fastroute.tcl with the layer adjustment from ROUTING_LAYER_ADJUSTMENT (config.mk) instead of 0.2,
# plus optional per-layer overrides ROUTING_LAYER_ADJUSTMENTS="met1:0.4 met2:0.2" (met1 also carries the rails and
# most pin access, so the detailed router can use less of it than global routing assumes).
set_global_routing_layer_adjustment $::env(MIN_ROUTING_LAYER)-$::env(MAX_ROUTING_LAYER) $::env(ROUTING_LAYER_ADJUSTMENT)
if {[info exists ::env(ROUTING_LAYER_ADJUSTMENTS)]} {
  foreach la $::env(ROUTING_LAYER_ADJUSTMENTS) {
    lassign [split $la :] layer adj
    set_global_routing_layer_adjustment $layer $adj
  }
}
set_routing_layers -clock $::env(MIN_CLK_ROUTING_LAYER)-$::env(MAX_ROUTING_LAYER)
set_routing_layers -signal $::env(MIN_ROUTING_LAYER)-$::env(MAX_ROUTING_LAYER)
