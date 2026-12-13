# MoS-NanoH on SKY130 (Caravel user project). Clock = Caravel wb_clk_i. 25 MHz target.
create_clock -name clk -period 40.0 [get_ports wb_clk_i]
set_input_delay  8.0 -clock clk [delete_from_list [all_inputs] [get_ports wb_clk_i]]
set_output_delay 8.0 -clock clk [all_outputs]
set_load 0.05 [all_outputs]
