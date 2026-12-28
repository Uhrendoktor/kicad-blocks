cmake_minimum_required(VERSION 3.20)
project(kicad_blocks LANGUAGES CXX)

include(FetchContent)
# Import the SDK helpers only. FETCHCONTENT_SOURCE_DIR_KUA selects a local checkout.
FetchContent_Declare(kua
    GIT_REPOSITORY https://github.com/Uhrendoktor/kicad-unstable-api.git
    GIT_TAG dc5963f845388658b4a439df3a70402b4b30eca6
    SOURCE_SUBDIR cmake)
FetchContent_MakeAvailable(kua)
include("${kua_SOURCE_DIR}/cmake/KuaPythonExtensions.cmake")

option(BLOCKS_TEST_HOST "Build for the standalone wxWidgets test host only" OFF)
if(NOT BLOCKS_TEST_HOST)
    set(editor_wx WX)
endif()
# KUA loads one module. Only IPC calls need a separate process, because
# Eeschema must be free to serve them on its main thread.
kua_add_python_extension(kicad_blocks_native ${editor_wx}
    ENTRY extension.py BINDINGS browser.cpp WORKER ipc_worker.py
    PYPROJECT pyproject.toml PACKAGES ../plugin/kicad-blocks/kicad_blocks)

if(BLOCKS_TEST_HOST)
    enable_testing()
    add_subdirectory(tests)
endif()

# Separate test module, never shipped with the Blocks extension.
option(BLOCKS_LIVE_CAPTURE "Build the opt-in live Eeschema preview capture driver" OFF)
if(BLOCKS_LIVE_CAPTURE)
    add_library(blocks_live_capture MODULE tests/live_capture.cpp)
    target_compile_features(blocks_live_capture PRIVATE cxx_std_17)
    target_include_directories(blocks_live_capture PRIVATE "${kua_SOURCE_DIR}/include")
    set_target_properties(blocks_live_capture PROPERTIES PREFIX "")
    if(BLOCKS_TEST_HOST)
        find_package(wxWidgets REQUIRED COMPONENTS core base aui propgrid)
        target_link_libraries(blocks_live_capture PRIVATE wxWidgets::wxWidgets)
    else()
        kua_apply_wx_build_config(blocks_live_capture "${KUA_WX_BUILD_CONFIG}")
    endif()
endif()
