# 50 MHz target (Tiny Tapeout boards clock designs at <= ~50 MHz). Pre-layout logic delay ~11.8 ns.
create_clock -name clk -period 20.0 [get_ports clk]
set_input_delay  4.0 -clock clk [delete_from_list [all_inputs] [get_ports clk]]
set_output_delay 4.0 -clock clk [all_outputs]
set_load 0.05 [all_outputs]
