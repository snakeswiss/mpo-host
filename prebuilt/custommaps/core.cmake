# The custom maps' part, compiled (prebuilt/README.md).
set_source_files_properties(${MPO_ROOT}/src/savempo/maps.o PROPERTIES EXTERNAL_OBJECT TRUE GENERATED FALSE)
target_sources(Core PRIVATE ${MPO_ROOT}/src/savempo/maps.o)
