cmake_minimum_required(VERSION 3.20)
project(kicad_blocks_native_bridge LANGUAGES CXX)

find_package(Threads REQUIRED)

add_library(kicad_blocks_native_bridge
    src/native_bridge_client.cpp
)
target_include_directories(kicad_blocks_native_bridge
    PUBLIC "${CMAKE_CURRENT_SOURCE_DIR}/include"
)
target_compile_features(kicad_blocks_native_bridge PUBLIC cxx_std_17)
set_target_properties(kicad_blocks_native_bridge PROPERTIES POSITION_INDEPENDENT_CODE ON)
target_link_libraries(kicad_blocks_native_bridge PUBLIC Threads::Threads)

if(WIN32)
    target_link_libraries(kicad_blocks_native_bridge PUBLIC ws2_32)
endif()

if(MSVC)
    target_compile_options(kicad_blocks_native_bridge PRIVATE /W4 /permissive-)
else()
    target_compile_options(kicad_blocks_native_bridge PRIVATE -Wall -Wextra -Wpedantic)
endif()

option(KICAD_BLOCKS_NATIVE_BRIDGE_BUILD_TESTS "Build the standalone native bridge integration test" ON)

if(KICAD_BLOCKS_NATIVE_BRIDGE_BUILD_TESTS)
    add_executable(native_bridge_client_test
        tests/native_bridge_client_test.cpp
    )
    target_link_libraries(native_bridge_client_test PRIVATE kicad_blocks_native_bridge)

    if(MSVC)
        target_compile_options(native_bridge_client_test PRIVATE /W4 /permissive-)
    else()
        target_compile_options(native_bridge_client_test PRIVATE -Wall -Wextra -Wpedantic)
    endif()
endif()
