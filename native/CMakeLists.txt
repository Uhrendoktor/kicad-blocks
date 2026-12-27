cmake_minimum_required(VERSION 3.20)
project(kicad_blocks LANGUAGES CXX)

include(FetchContent)
# Import the SDK helpers only. FETCHCONTENT_SOURCE_DIR_KUA selects a local checkout.
FetchContent_Declare(kua
    GIT_REPOSITORY https://github.com/Uhrendoktor/kicad-unstable-api.git
    GIT_TAG d50497cfff1ec0af430b707debd9e677d5fa57e7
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
