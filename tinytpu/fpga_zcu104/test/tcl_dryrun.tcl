# Runs the Tcl scripts of ../ (ZCU104) and ../../fpga_zed (the ZedBoard sensor build, and its SDK script both ways) under
# plain tclsh with every Vivado / SDK command replaced by a small fake, in a temporary copy of the folders. It catches syntax errors, wrong variable names and logic mistakes (the property check, the address
# assignment, the order of the board-programming steps); it cannot tell whether Vivado accepts the real names.
# Usage: tclsh tcl_dryrun.tcl <path of tinytpu/fpga_zcu104>
set src [file normalize [lindex $argv 0]]
set tmp [file join [expr {[info exists ::env(TMPDIR)] ? $::env(TMPDIR) : "/tmp"}] zcu104_dryrun_[pid]]
set tree [file join $tmp tinytpu]
file delete -force $tmp
file mkdir [file join $tree fpga_zcu104] [file join $tree fpga_zed sw] [file join $tree chip src] [file join $tree board_link] [file join $tree modelv5_link]
foreach f [glob -directory $src *.tcl *.xdc] { file copy $f [file join $tree fpga_zcu104] }
file copy [file join $src sw] [file join $tree fpga_zcu104 sw]
set zsrc [file join $src .. fpga_zed]
foreach f [glob -directory $zsrc *.tcl *.xdc *.v] { file copy $f [file join $tree fpga_zed] }
foreach f [glob -directory [file join $zsrc sw] *.c *.h] { file copy $f [file join $tree fpga_zed sw] }
file copy [file join $src .. board_link board_link.c] [file join $tree board_link]
file copy [file join $src .. board_link bench_window.h] [file join $tree board_link]
foreach f {modelv5_link.c mv5_pipeline.h} { file copy [file join $src .. modelv5_link $f] [file join $tree modelv5_link] }
file mkdir [file join $tmp modelV4 chainsim spec]
file copy [file join $src .. .. modelV4 chainsim spec feature_coeffs.h] [file join $tmp modelV4 chainsim spec]
file copy [file join $src .. chip src tiny_tpu_pe.v] [file join $tree chip src]
set here [file join $tree fpga_zcu104]

set stubs {
    set ::LOG {}
    proc note {args} { lappend ::LOG $args }
    proc exit {{c 0}} { error "EXIT $c" }
    proc params {} { return [array get ::P] }
    # ---- fake block design: cells, their properties and pins
    array set ::PROPS {
        zynq_ultra_ps_e {PSU__USE__M_AXI_GP0 PSU__USE__M_AXI_GP1 PSU__USE__M_AXI_GP2 PSU__MAXIGP0__DATA_WIDTH PSU__CRL_APB__PL0_REF_CTRL__FREQMHZ}
        processing_system7 {PCW_FPGA0_PERIPHERAL_FREQMHZ PCW_USE_M_AXI_GP0}
        ad7988_capture {CLK_HZ FS_HZ N_SAMPLES CNV_CYC LEAD SCK_HALF}
        axi_timer {enable_timer2 COUNT_WIDTH}
        axi_interconnect {NUM_MI NUM_SI}
        proc_sys_reset {}
    }
    array set ::PINS {
        zynq_ultra_ps_e {pl_clk0 pl_resetn0 maxihpm0_fpd_aclk}
        processing_system7 {FCLK_CLK0 FCLK_RESET0_N M_AXI_GP0_ACLK}
        ad7988_capture {s_axi_aclk s_axi_aresetn adc_cnv adc_sck adc_sdo}
        axi_timer {s_axi_aclk s_axi_aresetn capturetrig0}
        axi_interconnect {ACLK S00_ACLK M00_ACLK M01_ACLK M02_ACLK ARESETN S00_ARESETN M00_ARESETN M01_ARESETN M02_ARESETN}
        proc_sys_reset {slowest_sync_clk ext_reset_in interconnect_aresetn peripheral_aresetn}
        tiny_tpu_axi {s_axi_aclk s_axi_aresetn}
    }
    array set ::IFS {
        zynq_ultra_ps_e {M_AXI_HPM0_FPD:Master}
        processing_system7 {M_AXI_GP0:Master}
        ad7988_capture {s_axi:Slave}
        axi_timer {S_AXI:Slave}
        axi_interconnect {S00_AXI:Slave M00_AXI:Master M01_AXI:Master M02_AXI:Master}
        tiny_tpu_axi {s_axi:Slave}
    }
    proc create_project {args} { note create_project $args }
    proc get_board_parts {args} { return xilinx.com:zcu104:part0:1.1 }
    proc current_project {} { return proj }
    proc add_files {args} { note add_files $args }
    proc get_filesets {args} { return fs }
    proc update_compile_order {args} {}
    proc get_ipdefs {args} { return "xilinx.com:ip:[lindex [split [lindex $args end] :] 2]:1.0" }
    proc create_bd_design {n} { set ::BD 1 }
    proc create_bd_cell {args} {
        set name [lindex $args end]
        set vi [lsearch $args -vlnv]
        if {$vi >= 0} { set type [lindex [split [lindex $args [expr {$vi+1}]] :] 2] } else { set type [lindex $args [expr {[lsearch $args -reference] + 1}]] }
        set ::TYPE($name) $type
        return $name
    }
    proc apply_bd_automation {args} { note preset $args }
    proc get_bd_cells {args} { set n [lindex $args end]; if {![info exists ::TYPE($n)]} { error "no cell $n" }; return $n }
    proc list_property {cell} {
        set l {}
        foreach p $::PROPS($::TYPE($cell)) { if {$p ne $::DROP} { lappend l CONFIG.$p } }
        return $l
    }
    proc set_property {args} {
        if {[string match CONFIG.* [lindex $args 0]]} { set ::VAL([lindex $args 2].[lindex $args 0]) [lindex $args 1] } else { note set_property $args }
    }
    proc get_property {args} {
        set p [lindex $args 0]; set o [lindex $args 1]
        if {$p eq "CONFIG.FREQ_HZ"} { return $::FREQ }
        if {[string match CONFIG.* $p]} {
            set v $::VAL($o.$p)
            if {$::READBACK_WRONG ne "" && $p eq "CONFIG.$::READBACK_WRONG"} { return 1 }
            return $v
        }
        switch -- $p {
            NAME { return $o } OFFSET { return $::SEG($o,offset) } RANGE { return $::SEG($o,range) }
            PROGRESS { return 100% } STATUS { return Complete } SLACK { return 0.5 } DIRECTORY { return $::IMPL }
        }
        return ""
    }
    proc get_bd_pins {args} {
        set quiet [expr {[lsearch $args -quiet] >= 0}]
        set oi [lsearch $args -of_objects]
        if {$oi >= 0} { set c [lindex $args [expr {$oi+1}]]; set l {}; foreach p $::PINS($::TYPE($c)) { lappend l $c/$p }; return $l }
        set path [lindex $args end]; lassign [split $path /] c p
        if {[info exists ::TYPE($c)] && [lsearch $::PINS($::TYPE($c)) $p] >= 0} { return $path }
        if {$quiet} { return "" }; error "no pin $path"
    }
    proc get_bd_intf_pins {args} {
        set oi [lsearch $args -of_objects]
        if {$oi >= 0} {
            set c [lindex $args [expr {$oi+1}]]; set f [lindex $args end]; set l {}
            foreach e $::IFS($::TYPE($c)) {
                lassign [split $e :] n m
                if {[string match *Slave* $f] && $m eq "Slave"} { lappend l $c/$n }
            }
            return $l
        }
        set path [lindex $args end]; lassign [split $path /] c p
        if {[info exists ::TYPE($c)]} { foreach e $::IFS($::TYPE($c)) { if {[lindex [split $e :] 0] eq $p} { return $path } } }
        return ""
    }
    proc connect_bd_net {a b} { note net $a $b }
    proc connect_bd_intf_net {a b} { note intf $a $b }
    proc make_bd_intf_pins_external {args} { note external $args }
    proc create_bd_port {args} { note port $args }
    proc get_bd_ports {n} { return $n }
    proc get_bd_addr_spaces {args} { return ps/Data }
    proc get_bd_addr_segs {args} {
        set c [lindex $args [expr {[lsearch $args -of_objects] + 1}]]
        if {$c eq "ps/Data"} { return [lsort [array names ::ASSIGNED]] }
        return SEG_${c}_reg
    }
    proc create_bd_addr_seg {args} {
        set seg [lindex $args end-1]
        set ::ASSIGNED($seg) 1
        set ::SEG($seg,offset) [lindex $args [expr {[lsearch $args -offset] + 1}]]
        set ::SEG($seg,range) [lindex $args [expr {[lsearch $args -range] + 1}]]
    }
    proc validate_bd_design {} {}
    proc save_bd_design {} {}
    proc make_wrapper {args} {}
    proc get_files {args} { return [expr {[info exists ::BD] ? "system.bd" : ""}] }
    # ---- fake runs
    proc reset_run {r} {}
    proc launch_runs {args} { note launch $args }
    proc wait_on_run {r} {}
    proc get_runs {r} { return $r }
    proc open_run {args} {}
    proc close_design {} {}
    proc get_ports {args} { set p [lindex $args end]; return [expr {[lsearch -exact $::PORTS $p] >= 0 ? $p : ""}] }
    proc report_timing_summary {args} {}
    proc report_utilization {args} { return "| Block RAM Tile    |   75 |     0 |       140 | 53.57 |" }
    proc get_timing_paths {args} { return p }
    proc write_hwdef {args} {}
    proc write_sysdef {args} { note write_sysdef $args }
    set ::DROP {}; set ::READBACK_WRONG {}; set ::FREQ 100000000
    set ::PORTS {adc_cnv adc_sck adc_sdo hall_in}
}

set fails 0
proc check {ok what} { global fails; puts "[expr {$ok ? {PASS} : {FAIL}}]  $what"; if {!$ok} { incr fails } }
proc new_interp {} {
    global stubs
    set i [interp create]
    $i eval {set argv {}; set argc 0}
    $i eval $::stubs
    return $i
}
proc run {i script} {
    set out {}
    $i eval {rename puts real_puts; proc puts {args} {
        foreach a $args { if {[regexp {^(file|sock)[0-9a-f]+$} $a]} { return [real_puts {*}$args] } }
        append ::OUT [lindex $args end] "\n" }; set ::OUT {}}
    set rc [catch {$i eval [list source $script]} msg]
    return [list $rc $msg [$i eval {set ::OUT}]]
}
set ::stubs $stubs

# --- create_tinytpu_zcu104_project.tcl
set i [new_interp]
lassign [run $i [file join $here create_tinytpu_zcu104_project.tcl]] rc msg out
check [expr {$rc == 0 && [string match "*Block design 'system' built*" $out]}] "create script runs through with the stubbed Vivado: $msg"
check [string match "*tpu*0xA0000000*" [$i eval {array get ::SEG}]] "TPU segment assigned at 0xA0000000"
check [expr {[$i eval {set ::SEG(SEG_adc_reg,offset)}] eq "0xA0100000" && [$i eval {set ::SEG(SEG_adc_reg,range)}] eq "0x00100000" && [$i eval {set ::SEG(SEG_hall_timer_reg,offset)}] eq "0xA0020000"}] "capture block at 0xA0100000 (1 MB) and the timer at 0xA0020000"
check [expr {[$i eval {set ::VAL(adc.CONFIG.CLK_HZ)}] == 100000000 && [$i eval {set ::VAL(ps.CONFIG.PSU__MAXIGP0__DATA_WIDTH)}] == 32}] "the capture block is told the PL clock; HPM0 is 32-bit"
set log [$i eval {set ::LOG}]
check [expr {[lsearch -exact $log {net hall_in hall_timer/capturetrig0}] >= 0 && [lsearch -exact $log {net adc_cnv adc/adc_cnv}] >= 0 && [lsearch -exact $log {net adc_sdo adc/adc_sdo}] >= 0 && [lsearch -exact $log {net adc_sck adc/adc_sck}] >= 0}] "hall_in and the three ADC pins are wired"
set i [new_interp]; $i eval {set ::FREQ 99999001}
run $i [file join $here create_tinytpu_zcu104_project.tcl]
check [expr {[$i eval {set ::VAL(adc.CONFIG.CLK_HZ)}] == 99999001}] "a PS that gives 99.999001 MHz: the capture block gets exactly that"

# a property name this Vivado does not have must stop the script and name the neighbours
set i [new_interp]; $i eval {set ::DROP PSU__MAXIGP0__DATA_WIDTH}
lassign [run $i [file join $here create_tinytpu_zcu104_project.tcl]] rc msg out
check [expr {[string match "*block design step stopped*has no CONFIG.PSU__MAXIGP0__DATA_WIDTH*" $out]}] "an unknown property name stops the script and says which"
set i [new_interp]; $i eval {set ::READBACK_WRONG NUM_MI}
lassign [run $i [file join $here create_tinytpu_zcu104_project.tcl]] rc msg out
check [string match "*NUM_MI: set 3, reads back 1*" $out] "a property that reads back differently stops the script"
set i [new_interp]; $i eval {array set ::PINS {axi_timer {s_axi_aclk s_axi_aresetn}}}
lassign [run $i [file join $here create_tinytpu_zcu104_project.tcl]] rc msg out
check [string match "*no pin hall_timer/capturetrig0*" $out] "a missing pin stops the script and lists the cell's pins"

# --- build_bitstream.tcl (sources the create script itself)
set i [new_interp]
set impl [file join $tmp impl]; file mkdir $impl
foreach f {system_wrapper.sysdef system_wrapper.bit} { set fh [open [file join $impl $f] w]; puts $fh x; close $fh }
$i eval [list set ::IMPL $impl]
lassign [run $i [file join $here build_bitstream.tcl]] rc msg out
check [expr {[string match "*BUILD OK*" $out]}] "build_bitstream.tcl reaches BUILD OK with the stubs ([lindex [split $msg \n] 0])"
check [file exists [file join $here tinytpu_zcu104_project tinytpu_zcu104.sdk system_wrapper.hdf]] "the .hdf is put where sdk_build.tcl looks"
set i [new_interp]; $i eval [list set ::IMPL $impl]; $i eval {set ::PORTS {adc_cnv hall_in}}
lassign [run $i [file join $here build_bitstream.tcl]] rc msg out
check [string match "*names ports the design does not have*" $out] "a port in the xdc that the design lacks stops the build with the real port names"

set i [new_interp]; $i eval [list set ::IMPL $impl]; $i eval {set ::DROP PSU__MAXIGP0__DATA_WIDTH}
lassign [run $i [file join $here build_bitstream.tcl]] rc msg out
check [expr {[string match "*BUILD FAILED: the block design was not completed*" $out] && ![string match "*launch*" [$i eval {set ::LOG}]]}] "a failed block design stops build_bitstream.tcl before synthesis"

# --- sdk_build.tcl
set sdk [file join $here tinytpu_zcu104_project tinytpu_zcu104.sdk]
file mkdir $sdk
set fh [open [file join $sdk system_wrapper.hdf] w]; puts $fh x; close $fh
set fakesdk [file join $tmp sdk]
file mkdir [file join $fakesdk gnu aarch64 nt aarch64-none bin] [file join $fakesdk gnuwin bin]
set ::env(XILINX_SDK) $fakesdk
set sdkstubs {
    namespace eval hsi {}
    proc hsi::open_hw_design {f} {}
    proc hsi::current_hw_design {} { return hw }
    proc hsi::generate_app {args} {
        set d [lindex $args [expr {[lsearch $args -dir] + 1}]]
        set proc [lindex $args [expr {[lsearch $args -proc] + 1}]]
        file mkdir [file join $d empty_application_bsp $proc include]
        foreach f {lscript.ld Xilinx.spec} { set fh [open [file join $d $f] w]; puts $fh x; close $fh }
        set fh [open [file join $d Makefile] w]; puts $fh "CFLAGS := -MMD\nLIBS := -Wl,--start-group,-lxil,-lgcc,-lc,--end-group"; close $fh
        set fh [open [file join $d empty_application_bsp $proc include xparameters.h] w]; puts $fh x; close $fh
    }
    rename exec real_exec
    proc exec {args} {
        if {[lindex $args 0] eq "make"} {
            set d [lindex $args 2]
            if {[file isdirectory $d] && [file exists [file join $d Makefile]] && [string match *.c [lindex [glob -nocomplain -directory $d *.c] 0]]} {
                set fh [open [file join $d executable.elf] w]; puts $fh elf; close $fh
            }
            return ok
        }
        return [real_exec {*}$args]
    }
}
proc sdk_run {script {args {}}} {
    global sdkstubs
    set i [new_interp]
    $i eval [list set argv $args]
    $i eval $sdkstubs
    return [list $i [run $i $script]]
}
proc makefile {dir} { set fh [open [file join $dir sw_build base Makefile]]; set t [read $fh]; close $fh; return $t }
lassign [sdk_run [file join $here sdk_build.tcl]] i res
lassign $res rc msg out
check [string match "*SDK BUILD OK*" $out] "sdk_build.tcl reaches SDK BUILD OK with the stubs ([lindex [split $msg \n] 0])"
if {![string match "*SDK BUILD OK*" $out]} { puts $out }
set mk [makefile [file join $here tinytpu_zcu104_project]]
check [expr {[string match "*-DTPU_BASE=0xA0000000u*" $mk] && [string match "*-DADC_BASE=0xA0100000u*" $mk] && [string match "*-DHALL_TIMER_BASE=0xA0020000u*" $mk] && [string match "*-DHALL_TIMER_HZ=100000000u*" $mk] && [string match "*-lc,-lm*" $mk] && [string match "*-ffp-contract=off*" $mk]}] "the Makefile gets the board's addresses, timer clock, -lm and -ffp-contract=off"
foreach app {tinytpu_test modelv3_int4_test board_link sensor_test modelv5_int4_test modelv5_link power_test} {
    check [file exists [file join $here tinytpu_zcu104_project sw_build $app $app.elf]] "$app.elf produced"
}
proc app_mk {proj app} { set fh [open [file join $proj sw_build $app Makefile]]; set t [read $fh]; close $fh; return $t }
set p104 [file join $here tinytpu_zcu104_project]
check [expr {[string match "*-DBOARD_LINK_BAUD=921600*" [app_mk $p104 board_link]] && ![string match "*BAUD*" [app_mk $p104 sensor_test]]}] "board_link is built for 921600 baud, sensor_test is not"
check [string match "*-DMODELV5_BAUD=921600*" [app_mk $p104 modelv5_link]] "and so is modelv5_link"
foreach f {board_link.c sensor_io.h hall.c bench_window.h mg_features.h feature_coeffs.h} { check [file exists [file join $p104 sw_build board_link $f]] "board_link gets $f" }
foreach f {sensor_test.c sensor_io.h hall.c hall.h} { check [file exists [file join $here tinytpu_zcu104_project sw_build sensor_test $f]] "sensor_test gets $f" }

# --- run_on_board.tcl
set fh [open [file join $sdk system_wrapper.bit] w]; puts $fh x; close $fh
file mkdir [file join $sdk hw]
set init [file join $sdk hw psu_init.tcl]
proc write_init {procs} { global init; set fh [open $init w]; foreach p $procs { puts $fh "proc $p {} { note $p }" }; close $fh }
proc board_run {procs {app tinytpu_test}} {
    global here sdk
    write_init $procs
    set elf [file join $here tinytpu_zcu104_project sw_build $app $app.elf]
    file mkdir [file dirname $elf]
    set fh [open $elf w]; puts $fh elf; close $fh
    set i [new_interp]
    $i eval {
        foreach c {connect fpga rst dow con mask_write loadhw configparams} { proc $c {args} "note $c \$args" }
        proc after {args} {}
        proc targets {args} {
            note targets $args
            if {[lsearch $args -target-properties] >= 0} { return [list [dict create name PSU jtag_cable_name "Fake ZCU104 cable"]] }
            if {[lsearch $args -set] >= 0} {
                set f [lindex $args end]
                if {[string match {*xczu7**} $f] || [string match {*A53*#0*} $f] || [string match {*PSU*} $f] || [string match {*APU**} $f] || [string match {*"PL"*} $f]} { return }
                error "no targets found with filter"
            }
            return targets
        }
    }
    $i eval [list set argv [list $app]]
    return [list $i [run $i [file join $here run_on_board.tcl]]]
}
lassign [board_run {psu_init psu_ps_pl_isolation_removal psu_ps_pl_reset_config}] i res
lassign $res rc msg out
check [string match "*tinytpu_test started*" $out] "run_on_board.tcl starts the program with the stubs ([lindex [split $msg \n] 0])"
if {![string match "*tinytpu_test started*" $out]} { puts $out }
set order {}
foreach e [$i eval {set ::LOG}] { lappend order [lindex $e 0] }
set want {rst fpga loadhw configparams psu_init psu_ps_pl_isolation_removal psu_ps_pl_reset_config rst dow configparams con}
set seen {}
foreach o $order { if {[lsearch $want $o] >= 0} { lappend seen $o } }
check [expr {$seen eq $want}] "order: reset the system, bitstream, hardware definition, psu_init, isolation removal, reset config, then reset the A53, download, run ($seen)"
lassign [board_run {psu_init psu_ps_pl_reset_config}] i res
check [string match "*has no psu_ps_pl_isolation_removal*" [lindex $res 2]] "a psu_init.tcl without a needed proc stops with the list of procs it has"

# --- the ZedBoard sensor build, and the ZedBoard SDK script both ways
set zed [file join $tree fpga_zed]
set i [new_interp]
lassign [run $i [file join $zed create_tinytpu_zed_sensor_project.tcl]] rc msg out
check [expr {$rc == 0 && [string match "*Block design 'system' built*" $out]}] "ZedBoard sensor create script runs through: $msg [string range $out 0 300]"
check [expr {[$i eval {set ::SEG(SEG_tpu_reg,offset)}] eq "0x43C00000" && [$i eval {set ::SEG(SEG_adc_reg,offset)}] eq "0x43D00000" && [$i eval {set ::SEG(SEG_hall_timer_reg,offset)}] eq "0x43C10000"}] "ZedBoard addresses: PE 0x43C00000 (as before), capture 0x43D00000, timer 0x43C10000"
set i [new_interp]; $i eval [list set ::IMPL $impl]
lassign [run $i [file join $zed build_sensor_bitstream.tcl]] rc msg out
check [expr {[string match "*Block RAM Tile*BUILD OK*" $out]}] "build_sensor_bitstream.tcl reaches BUILD OK and prints the block RAM line ([lindex [split $msg \n] 0])"
check [expr {![file exists [file join $zed tinytpu_zed_project]]}] "the sensor build writes nothing into the PE-only project"
file mkdir [file join $fakesdk gnu aarch32 nt gcc-arm-none-eabi bin]
foreach proj {tinytpu_zed tinytpu_zed_sensor} {
    set d [file join $zed ${proj}_project ${proj}.sdk]; file mkdir $d
    set fh [open [file join $d system_wrapper.hdf] w]; puts $fh x; close $fh
}
lassign [sdk_run [file join $zed sdk_build.tcl]] i res
lassign $res rc msg out
set mk [makefile [file join $zed tinytpu_zed_project]]
check [expr {[string match "*SDK BUILD OK*" $out] && ![string match "*ADC_BASE*" $mk] && ![string match "*TPU_BASE*" $mk]}] "PE-only ZedBoard sdk_build.tcl still builds, with no sensor addresses ([lindex [split $msg \n] 0])"
check [string match "*-ffp-contract=off*" $mk] "ZedBoard programs are built with -ffp-contract=off"
foreach app {tinytpu_model_test tinytpu_test modelv2_int4_test modelv3_int4_test board_link modelv5_int4_test modelv5_link} {
    check [file exists [file join $zed tinytpu_zed_project sw_build $app $app.elf]] "PE-only $app.elf"
}
lassign [sdk_run [file join $zed sdk_build.tcl] sensor] i res
lassign $res rc msg out
set mk [makefile [file join $zed tinytpu_zed_sensor_project]]
check [expr {[string match "*SDK BUILD OK*" $out] && [string match "*-DADC_BASE=0x43D00000u*" $mk] && [string match "*-DHALL_TIMER_BASE=0x43C10000u*" $mk]}] "sdk_build.tcl sensor builds with the sensor addresses ([lindex [split $msg \n] 0])"
foreach app {tinytpu_test modelv3_int4_test board_link sensor_test modelv5_int4_test modelv5_link} {
    check [file exists [file join $zed tinytpu_zed_sensor_project sw_build $app $app.elf]] "sensor $app.elf"
}
check [string match "*-DBOARD_LINK_BAUD=230400*" [app_mk [file join $zed tinytpu_zed_sensor_project] board_link]] "ZedBoard sensor board_link is built for 230400 baud"
check [expr {![string match "*BAUD*" [app_mk [file join $zed tinytpu_zed_project] board_link]]}] "the PE-only board_link keeps 115200"
check [expr {[string match "*-DMODELV5_BAUD=230400*" [app_mk [file join $zed tinytpu_zed_sensor_project] modelv5_link]] && ![string match "*BAUD*" [app_mk [file join $zed tinytpu_zed_project] modelv5_link]]}] "and so does modelv5_link"

file delete -force $tmp
puts [expr {$fails ? "\nTCL DRY RUN FAILED: $fails check(s)" : "\nALL TCL DRY-RUN CHECKS PASSED"}]
exit [expr {$fails != 0}]
