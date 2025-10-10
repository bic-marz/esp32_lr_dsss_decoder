find_package(PkgConfig)

PKG_CHECK_MODULES(PC_GR_LRDSSS gnuradio-lrdsss)

FIND_PATH(
    GR_LRDSSS_INCLUDE_DIRS
    NAMES gnuradio/lrdsss/api.h
    HINTS $ENV{LRDSSS_DIR}/include
        ${PC_LRDSSS_INCLUDEDIR}
    PATHS ${CMAKE_INSTALL_PREFIX}/include
          /usr/local/include
          /usr/include
)

FIND_LIBRARY(
    GR_LRDSSS_LIBRARIES
    NAMES gnuradio-lrdsss
    HINTS $ENV{LRDSSS_DIR}/lib
        ${PC_LRDSSS_LIBDIR}
    PATHS ${CMAKE_INSTALL_PREFIX}/lib
          ${CMAKE_INSTALL_PREFIX}/lib64
          /usr/local/lib
          /usr/local/lib64
          /usr/lib
          /usr/lib64
          )

include("${CMAKE_CURRENT_LIST_DIR}/gnuradio-lrdsssTarget.cmake")

INCLUDE(FindPackageHandleStandardArgs)
FIND_PACKAGE_HANDLE_STANDARD_ARGS(GR_LRDSSS DEFAULT_MSG GR_LRDSSS_LIBRARIES GR_LRDSSS_INCLUDE_DIRS)
MARK_AS_ADVANCED(GR_LRDSSS_LIBRARIES GR_LRDSSS_INCLUDE_DIRS)
