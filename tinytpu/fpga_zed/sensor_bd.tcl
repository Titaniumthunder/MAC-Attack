# The block-design steps the two sensor builds share: ../fpga_zcu104/create_tinytpu_zcu104_project.tcl and
# create_tinytpu_zed_sensor_project.tcl source this file.

proc ipv {name} { return [lindex [lsort [get_ipdefs -all "xilinx.com:ip:${name}:*"]] end] }

# Sets CONFIG.<name> on a cell and reads it back. A name this Vivado does not know is an error that lists the names it
# does know (a silently ignored property would build the wrong hardware). optional: only a warning (defaults are right).
proc set_cfg {cell opt args} {
    set have [list_property $cell]
    foreach {k v} $args {
        if {[lsearch -exact $have CONFIG.$k] < 0} {
            set hint [lsearch -all -inline -nocase -glob $have "CONFIG.*[lindex [split $k _] end]*"]
            if {$opt} { puts "WARNING: $cell has no CONFIG.$k (left at its default). Similar: $hint"; continue }
            error "$cell has no CONFIG.$k in this Vivado. Similar names: $hint"
        }
        set_property CONFIG.$k $v $cell
        set got [get_property CONFIG.$k $cell]
        # numbers are compared as numbers and within 1 %: the PS works its clock out from divisors
        if {[string is double -strict $got] && [string is double -strict $v]} {
            if {abs($got - $v) > 0.01 * abs($v)} { error "$cell CONFIG.$k: set $v, reads back $got" }
        } elseif {$got ne $v} {
            error "$cell CONFIG.$k: set $v, reads back $got"
        }
    }
}

# A pin or interface pin that must exist: when it does not, the error lists what the cell does have
proc pin {path} {
    set p [get_bd_pins -quiet $path]
    if {$p eq ""} {
        set c [lindex [split $path /] 0]
        error "no pin $path. Pins of $c: [get_bd_pins -quiet -of_objects [get_bd_cells $c]]"
    }
    return $p
}
proc pin_if {path} {
    set p [get_bd_intf_pins -quiet $path]
    if {$p eq ""} {
        set c [lindex [split $path /] 0]
        error "no interface pin $path. Interface pins of $c: [get_bd_intf_pins -quiet -of_objects [get_bd_cells $c]]"
    }
    return $p
}
proc slave_if {cell} {
    set p [get_bd_intf_pins -quiet -of_objects [get_bd_cells $cell] -filter {MODE == Slave}]
    if {[llength $p] != 1} { error "expected one AXI slave interface on $cell, found: $p" }
    return $p
}

# The AD7988-1 capture block and the Hall sensor's AXI Timer on interconnect masters first_mi and first_mi + 1, and the
# four pins adc_cnv, adc_sck, adc_sdo, hall_in. clk and resetn are pin paths.
proc add_sensor_blocks {clk resetn ic first_mi} {
    set adc [create_bd_cell -type module -reference ad7988_capture adc]
    # the real clock, so that 96,000 samples/s is exact for it (a PS asked for 100 MHz may give 99.999)
    set_cfg $adc 0 CLK_HZ [get_property CONFIG.FREQ_HZ [pin $clk]]
    # 32-bit timer, one timer, capture trigger active high (the IP's defaults, PG079 chapter 4); the software puts it
    # in capture mode with Auto Reload/Hold = 1, so every pulse overwrites the capture register.
    set tmr [create_bd_cell -type ip -vlnv [ipv axi_timer] hall_timer]
    set_cfg $tmr 1 enable_timer2 0

    set m $first_mi
    foreach cell {adc hall_timer} {
        set mi [format M%02d $m]
        connect_bd_intf_net [get_bd_intf_pins $ic/${mi}_AXI] [slave_if $cell]
        foreach p [list $ic/${mi}_ACLK $cell/s_axi_aclk] { connect_bd_net [pin $clk] [pin $p] }
        foreach p [list $ic/${mi}_ARESETN $cell/s_axi_aresetn] { connect_bd_net [pin $resetn] [pin $p] }
        incr m
    }
    foreach {name dir to} {adc_cnv O adc/adc_cnv  adc_sck O adc/adc_sck  adc_sdo I adc/adc_sdo  hall_in I hall_timer/capturetrig0} {
        create_bd_port -dir $dir $name
        connect_bd_net [get_bd_ports $name] [pin $to]
    }
}

# Fixed addresses (the C code is built with them), not whatever the tool picks. Same call and segment names as the
# BD Tcl Vivado 2019.1 itself wrote for the ZedBoard projects (hw_handoff/system_bd.tcl): create_bd_addr_seg, tpu/s_axi/reg0.
proc assign_fixed {space args} {
    foreach {cell base range} $args {
        set segs [get_bd_addr_segs -of_objects [get_bd_cells $cell]]
        if {[llength $segs] != 1} { error "expected one address segment on $cell, found: $segs" }
        create_bd_addr_seg -range $range -offset $base [get_bd_addr_spaces $space] $segs SEG_${cell}_reg
    }
}
