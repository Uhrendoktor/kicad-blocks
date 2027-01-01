cmake_minimum_required(VERSION 3.27) # wxWidgets imported target
find_package(wxWidgets REQUIRED COMPONENTS core base aui propgrid stc)
target_link_libraries(kicad_blocks_native PRIVATE wxWidgets::wxWidgets)

add_executable(blocks_gui smoke.cpp "${kua_SOURCE_DIR}/src/module_loader.cpp")
target_compile_features(blocks_gui PRIVATE cxx_std_17)
target_include_directories(blocks_gui PRIVATE "${kua_SOURCE_DIR}/src" "${kua_SOURCE_DIR}/include")
target_link_libraries(blocks_gui PRIVATE wxWidgets::wxWidgets ${CMAKE_DL_LIBS})
# The smoke host owns a real wxAuiManager, not a sizer-based AUI test double.
add_dependencies(blocks_gui kicad_blocks_native)
add_test(NAME browser COMMAND Python3::Interpreter "${CMAKE_CURRENT_SOURCE_DIR}/smoke.py"
    "$<TARGET_FILE:blocks_gui>" "$<TARGET_FILE:kicad_blocks_native>")
set_tests_properties(browser PROPERTIES TIMEOUT 60)
