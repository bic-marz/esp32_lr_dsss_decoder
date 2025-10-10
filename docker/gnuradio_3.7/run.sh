#!/bin/bash

if [[ "$OSTYPE" == "linux-gnu"* ]]; then
    export DISPLAY=$DISPLAY
    XSOCKET=/tmp/.X11-unix
elif [[ "$OSTYPE" == "darwin"* ]]; then
    export DISPLAY=host.docker.internal:0
    XSOCKET=
elif [[ "$OSTYPE" == "msys" || "$OSTYPE" == "win32" ]]; then
    export DISPLAY=$(cat /etc/resolv.conf | grep nameserver | awk '{print $2}'):0
    XSOCKET=
fi

xhost +local:docker

docker run -it \
    -e DISPLAY=$DISPLAY \
    ${XSOCKET:+-v $XSOCKET:$XSOCKET} \
    --mount type=bind,source="$(pwd)/data",target=/data \
    seemoo_env
