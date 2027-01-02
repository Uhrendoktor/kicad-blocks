cmake_minimum_required(VERSION 3.20)
project(kicad_blocks LANGUAGES CXX)

include(FetchContent)
# Import the SDK helpers only. FETCHCONTENT_SOURCE_DIR_KUA selects a local checkout.
FetchContent_Declare(kua
    GIT_REPOSITORY https://github.com/Uhrendoktor/kicad-unstable-api.git
    GIT_TAG 3ff2ededdea4787ce8aab254473cf8208e3ec947
    SOURCE_SUBDIR cmake)
FetchContent_MakeAvailable(kua)
include("${kua_SOURCE_DIR}/cmake/KuaPythonExtensions.cmake")

option(BLOCKS_TEST_HOST "Build for the standalone wxWidgets test host only" OFF)
if(NOT BLOCKS_TEST_HOST)
    set(editor_wx WX)
endif()
# KUA archives package directories recursively. Stage only the modules in
# the source release to keep build and release contents identical.
set(domain_manifest "${CMAKE_CURRENT_SOURCE_DIR}/domain-files.txt")
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${domain_manifest}")
file(STRINGS "${domain_manifest}" domain_files)
file(SHA256 "${domain_manifest}" domain_key)
set(domain_dir "${CMAKE_CURRENT_BINARY_DIR}/domain/${domain_key}/kicad_blocks")
foreach(module IN LISTS domain_files)
    if(NOT module MATCHES "^[a-z_]+[.]py$")
        message(FATAL_ERROR "Invalid Blocks module name: ${module}")
    endif()
    configure_file("kicad_blocks/${module}" "${domain_dir}/${module}" COPYONLY)
endforeach()

# Generate the dependency list offline. Fetch the pinned generated bindings
# only for packaging on hosts without a published interpreter-specific wheel.
set(worker_deps "${CMAKE_CURRENT_BINARY_DIR}/worker/requirements.txt")
set(prepare_worker "${CMAKE_CURRENT_SOURCE_DIR}/worker_requirements.py")
add_custom_command(OUTPUT "${worker_deps}"
    COMMAND Python3::Interpreter "${prepare_worker}" "${worker_deps}"
    DEPENDS "${prepare_worker}" requirements.txt kicad-python.lock VERBATIM)

# KUA loads one module. Only IPC calls need a separate process, because
# Eeschema must be free to serve them on its main thread.
kua_add_python_extension(kicad_blocks_native ${editor_wx}
    ENTRY bridge/extension.py
    BINDINGS ui/editor.cpp
    WORKER bridge/ipc_worker.py WORKER_REQUIREMENTS "${worker_deps}"
    PYPROJECT pyproject.toml PACKAGES "${domain_dir}")
if(TARGET kicad_blocks_native_ipc_installer)
    add_custom_target(blocks_worker_bindings
        COMMAND Python3::Interpreter "${prepare_worker}" "${worker_deps}" --fetch
        DEPENDS "${worker_deps}" VERBATIM)
    add_dependencies(kicad_blocks_native_ipc_installer blocks_worker_bindings)
endif()

if(BLOCKS_TEST_HOST)
    enable_testing()
    add_subdirectory(tests)
else()
    # Use the same wx port, ABI, build type and library search path as KiCad.
    # Older KUA manifests export only core, base and aui.
    get_target_property(blocks_wx_libs kicad_blocks_native LINK_LIBRARIES)
    foreach(component IN ITEMS stc propgrid)
        if(NOT "${blocks_wx_libs}" MATCHES "_${component}")
            foreach(lib IN LISTS blocks_wx_libs)
                if(lib MATCHES "wx.*_core")
                    string(REPLACE "_core" "_${component}" wx_component "${lib}")
                    target_link_libraries(kicad_blocks_native PRIVATE "${wx_component}")
                    break()
                endif()
            endforeach()
        endif()
    endforeach()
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
