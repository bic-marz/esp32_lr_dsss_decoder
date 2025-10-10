FROM ubuntu:18.04

ENV DEBIAN_FRONTEND=noninteractive

# Basic deps
RUN apt-get update && apt-get install -y \
    git cmake g++ python2.7-dev \
    libboost-all-dev libgmp-dev swig \
    libfftw3-dev libcomedi-dev libcppunit-dev \
    libgsl-dev libusb-dev libqt5opengl5-dev \
    qttools5-dev qttools5-dev-tools \
    liblog4cpp5-dev libzmq3-dev \
    libvolk1-dev libsndfile1-dev \
    libuhd-dev uhd-host pkg-config \
    doxygen gnuradio

# I am not sure how muuch are these needed
RUN apt-get install -y python2.7
RUN curl https://bootstrap.pypa.io/pip/2.7/get-pip.py -o get-pip.py && python2.7 get-pip.py && rm get-pip.py
RUN apt-get install -y python-mako
RUN apt-get update && apt-get install -y \
  python-yaml python-numpy \
  gir1.2-gtk-3.0 libgtk-3-dev \
  gir1.2-pango-1.0 libpango1.0-dev \
  gir1.2-cairo-1.0 libcairo2-dev
RUN apt -y install libvolk1-bin

# Install gr-wifi-dsss hui
RUN git clone https://github.com/hui811116/gr-wifi-dsss.git /gr-wifi-dsss && \
    cd /gr-wifi-dsss && mkdir build && cd build && \
    cmake .. -DPYTHON_EXECUTABLE=/usr/bin/python2.7 -DENABLE_PYTHON=ON && make -j$(nproc) && make install && ldconfig

# Install gr-gadgets
RUN git clone https://github.com/hui811116/gr-gadget /gr-gadget && \
    cd /gr-gadget && mkdir build && cd build && \
    cmake .. -DPYTHON_EXECUTABLE=/usr/bin/python2.7 -DENABLE_PYTHON=ON && make -j$(nproc) && make install && ldconfig

# Install kantoons gr-dsss decoder from kantoon
RUN git clone https://codeberg.org/kantooon/gr-dsss.git /gr-kantoon-dsss && \
    cd /gr-kantoon-dsss && mkdir build && cd build && \
    cmake .. -DPYTHON_EXECUTABLE=/usr/bin/python2.7 -DENABLE_PYTHON=ON && make -j$(nproc) && make install && ldconfig

RUN git clone https://github.com/bastibl/gr-foo /gr-foo \
    && cd /gr-foo \
    && git checkout maint-3.7 \
    && mkdir build \
    && cd build \
    && cmake .. \
    && make \
    && make install \
    && ldconfig
 
RUN git clone https://github.com/bastibl/gr-ieee802-11 /gr-ieee802-11 \
    && cd /gr-ieee802-11 \
    && git checkout maint-3.7 \
    && mkdir build \
    && cd build \
    && cmake .. \
    && make \
    && make install \
    && ldconfig

RUN apt -y install netcat

# Set environment (optional for Python modules)
ENV PYTHONPATH=/usr/local/lib/python2.7/dist-packages:$PYTHONPATH
ENV LD_LIBRARY_PATH=/usr/local/lib:$LD_LIBRARY_PATH

