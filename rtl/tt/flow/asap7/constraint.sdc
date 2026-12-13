# ASAP7 libs use ps. 400 MHz target; pre-layout logic delay ~2.3 ns.
create_clock -name clk -period 2500 [get_ports clk]
set_input_delay  250 -clock clk [delete_from_list [all_inputs] [get_ports clk]]
set_output_delay 250 -clock clk [all_outputs]
