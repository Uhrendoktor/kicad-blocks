cmake_minimum_required(VERSION 3.20)
project(kicad_blocks LANGUAGES CXX)

include(FetchContent)
# Import the SDK helpers only. FETCHCONTENT_SOURCE_DIR_KUA selects a local checkout.
FetchContent_Declare(kua
    GIT_REPOSITORY https://github.com/Uhrendoktor/kicad-unstable-api.git
    GIT_TAG 059945f6009cb28e679992a08c42e299257ab65b
    SOURCE_SUBDIR cmake)
FetchContent_MakeAvailable(kua)
include("${kua_SOURCE_DIR}/cmake/KuaPythonExtensions.cmake")

option(BLOCKS_TEST_HOST "Build for the standalone wxWidgets test host only" OFF)
if(NOT BLOCKS_TEST_HOST)
    set(editor_wx WX)
endif()
set(plugin ../plugin/kicad-blocks)
kua_add_python_extension(kicad_blocks_native ${editor_wx}
    ENTRY browser.py BINDINGS browser.cpp PYPROJECT pyproject.toml
    PACKAGES ${plugin}/kicad_blocks ${plugin}/place_imported_layout.py __main__.py)
target_compile_definitions(kicad_blocks_native PRIVATE
    BLOCKS_PYTHON="$<TARGET_FILE:Python3::Interpreter>")

if(BLOCKS_TEST_HOST)
    enable_testing()
    add_subdirectory(tests)
endif()
