cmake_minimum_required(VERSION 3.21)
project(TectonicPlanet LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

find_package(Qt6 6.2 REQUIRED COMPONENTS Core Gui Widgets)

add_executable(tectonic_planet main.cpp)
target_link_libraries(tectonic_planet PRIVATE Qt6::Core Qt6::Gui Qt6::Widgets)

if(WIN32)
    find_program(WINDEPLOYQT_EXECUTABLE windeployqt
        HINTS "${Qt6_DIR}/../../../bin")
    if(WINDEPLOYQT_EXECUTABLE)
        add_custom_command(TARGET tectonic_planet POST_BUILD
            COMMAND "${WINDEPLOYQT_EXECUTABLE}" --no-translations "$<TARGET_FILE:tectonic_planet>"
            COMMENT "Copying Qt runtime dependencies next to tectonic_planet.exe")
    else()
        message(WARNING "windeployqt was not found; the application may not start without Qt DLLs on PATH")
    endif()
endif()

if(MSVC)
    target_compile_options(tectonic_planet PRIVATE /W4 /permissive- /Zc:__cplusplus)
else()
    target_compile_options(tectonic_planet PRIVATE -Wall -Wextra -Wpedantic)
endif()

include(CTest)
if(BUILD_TESTING)
    add_test(NAME planet_self_test COMMAND tectonic_planet --self-test)
endif()