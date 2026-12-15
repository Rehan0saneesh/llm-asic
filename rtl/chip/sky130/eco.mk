# Run an OpenROAD script inside the ORFS environment (platform/design variables exported by the ORFS Makefile):
#   cd $FLOW_HOME && make -f Makefile -f <this>/eco.mk DESIGN_CONFIG=<config.mk> FLOW_VARIANT=<v> ECO_TCL=<script> do-tcl
.PHONY: do-tcl
do-tcl:
	$(OPENROAD_CMD) $(ECO_TCL)
