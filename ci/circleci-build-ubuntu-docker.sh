#!/usr/bin/env bash

#
# Build for Raspbian and debian in a docker container
#

cd ~/project

git submodule update --init opencpn-libs

ls -la ~/project

# bailout on errors and echo commands.
set -x
sudo apt-get -y --allow-unauthenticated update

DOCKER_SOCK="unix:///var/run/docker.sock"

echo "DOCKER_OPTS=\"-H tcp://127.0.0.1:2375 -H $DOCKER_SOCK -s devicemapper\"" | sudo tee /etc/default/docker > /dev/null
sudo service docker restart
sleep 5;

if [ "$BUILD_ENV" = "raspbian" ]; then
    docker run --rm --privileged multiarch/qemu-user-static:register --reset
else
    docker run --rm --privileged multiarch/qemu-user-static --reset -p yes
fi

docker run --privileged -d -ti -e "container=docker"  \
    -e "CIRCLECI=$CIRCLECI" \
    -e "CIRCLE_BRANCH=$CIRCLE_BRANCH" \
    -e "CIRCLE_TAG=$CIRCLE_TAG" \
    -e "CIRCLE_PROJECT_USERNAME=$CIRCLE_PROJECT_USERNAME" \
    -e "CIRCLE_PROJECT_REPONAME=$CIRCLE_PROJECT_REPONAME" \
    -e "GIT_REPOSITORY_SERVER=$GIT_REPOSITORY_SERVER" \
    -e "OCPN_TARGET=$OCPN_TARGET" \
    -e "BUILD_GTK3=$BUILD_GTK3" \
    -e "WX_VER=$WX_VER" \
    -e "BUILD_ENV=$BUILD_ENV" \
    -e "TZ=$TZ" \
    -e "DEBIAN_FRONTEND=$DEBIAN_FRONTEND" \
    -v $(pwd):/ci-source:rw -v ~/source_top:/source_top $DOCKER_IMAGE /bin/bash

DOCKER_CONTAINER_ID=$(docker ps | grep $DOCKER_IMAGE | awk '{print $1}')

echo "Target build: $OCPN_TARGET"
# Construct and run build script
rm -f build.sh

delimstrnum=1

if [ "$BUILD_ENV" = "raspbian" ]; then
    if [ "$OCPN_TARGET" = "buster-armhf" ]; then
        cat >> build.sh << EOF$delimstrnum
        # cmake 3.16 has a bug that stops the build to use an older version
        install_packages cmake=3.13.4-1 cmake-data=3.13.4-1
EOF$delimstrnum
$delimstrnum=$(($delimstrnum + 1))
    else
        cat >> build.sh << EOF$delimstrnum
        install_packages cmake cmake-data
EOF$delimstrnum
        $delimstrnum=$(($delimstrnum + 1))
    fi
    if [ "$OCPN_TARGET" = "bullseye-armhf" ]; then
        cat >> build.sh << EOF$delimstrnum
        curl http://mirrordirector.raspbian.org/raspbian.public.key  | apt-key add -
        curl http://archive.raspbian.org/raspbian.public.key  | apt-key add -
        sudo apt -q --allow-unauthenticated update
        sudo apt --allow-unauthenticated install devscripts equivs wget git lsb-release
        sudo mk-build-deps -ir ci-source/ci/control
        sudo apt-get --allow-unauthenticated install -f
EOF$delimstrnum
        $delimstrnum=$(($delimstrnum + 1))
    else
        cat >> build.sh << EOF$delimstrnum
        install_packages git build-essential devscripts equivs gettext wx-common libgtk2.0-dev libwxbase3.0-dev libwxgtk3.0-dev libbz2-dev libcurl4-openssl-dev libexpat1-dev libcairo2-dev libarchive-dev liblzma-dev libexif-dev lsb-release
EOF$delimstrnum
        $delimstrnum=$(($delimstrnum + 1))
    fi
else
    if [ "$OCPN_TARGET" = "bullseye-armhf" ] ||
       [ "$OCPN_TARGET" = "bullseye-arm64" ] ||
       [ "$OCPN_TARGET" = "bookworm-armhf" ] ||
       [ "$OCPN_TARGET" = "bookworm-arm64" ] ||
       [ "$OCPN_TARGET" = "bookworm" ] ||
       [ "$OCPN_TARGET" = "trixie-armhf" ] ||
       [ "$OCPN_TARGET" = "trixie-arm64" ] ||
       [ "$OCPN_TARGET" = "trixie" ] ||
       [ "$OCPN_TARGET" = "forky-arm64" ] ||
       [ "$OCPN_TARGET" = "forky" ] ||
       [ "$OCPN_TARGET" = "buster-armhf" ]; then
        cat >> build.sh << EOF$delimstrnum
        echo 'debconf debconf/frontend select Noninteractive' | debconf-set-selections
        apt-get -qq --allow-unauthenticated update && DEBIAN_FRONTEND='noninteractive' TZ='America/New_York' apt-get -y --no-install-recommends --allow-change-held-packages install tzdata
        apt-get -y --fix-missing install --allow-change-held-packages --allow-unauthenticated  \
        devscripts equivs wget git build-essential gettext wx-common libgtk2.0-dev libbz2-dev libcurl4-openssl-dev libexpat1-dev libcairo2-dev libarchive-dev liblzma-dev libexif-dev lsb-release openssl libssl-dev
EOF$delimstrnum
        $delimstrnum=$(($delimstrnum + 1))
        if [ "$OCPN_TARGET" = "bullseye-armhf" ] ||
           [ "$OCPN_TARGET" = "bullseye-arm64" ] ||
           [ "$OCPN_TARGET" = "bookworm-armhf" ] ||
           [ "$OCPN_TARGET" = "bookworm-arm64" ] ||
           [ "$OCPN_TARGET" = "bookworm" ] ||
           [ "$OCPN_TARGET" = "buster-armhf" ]; then
                cat >> build.sh << EOF$delimstrnum
                apt-get -y --fix-missing --allow-change-held-packages --allow-unauthenticated install software-properties-common
EOF$delimstrnum
            $delimstrnum=$(($delimstrnum + 1))
        fi
        if [ "$OCPN_TARGET" = "buster-armhf" ] ||
           [ "$OCPN_TARGET" = "bullseye-arm64" ]; then
            echo "BUILD_GTK3: $BUILD_GTK3"
            if [ ! -n "$BUILD_GTK3" ] || [ "$BUILD_GTK3" = "false" ]; then
                echo "Building for GTK2"
                cat >> build.sh << EOF$delimstrnum
                apt-get -y --no-install-recommends --fix-missing --allow-change-held-packages --allow-unauthenticated install libwxgtk3.0-dev
EOF$delimstrnum
                $delimstrnum=$(($delimstrnum + 1))
            else
                echo "Building for GTK3"
                cat >> build.sh << EOF$delimstrnum
                apt-get -y --no-install-recommends --fix-missing --allow-change-held-packages --allow-unauthenticated install libwxgtk3.0-gtk3-dev
EOF$delimstrnum
                $delimstrnum=$(($delimstrnum + 1))
            fi
        fi
        echo "WX_VER: $WX_VER"
        if [ ! -n "$WX_VER" ] || [ "$WX_VER" = "30" ]; then
            echo "Building for WX30"
            cat >> build.sh << EOF$delimstrnum
            apt-get -y --no-install-recommends --fix-missing --allow-change-held-packages --allow-unauthenticated install libwxbase3.0-dev
EOF$delimstrnum
            $delimstrnum=$(($delimstrnum + 1))
        elif [ "$WX_VER" = "32" ]; then
            echo "Building for WX32"
            if [ "$OCPN_TARGET" = "bullseye-armhf" ] || [ "$OCPN_TARGET" = "bullseye-arm64" ]; then
                cat >> build.sh << EOF$delimstrnum
                echo "deb [trusted=yes] https://ppa.launchpadcontent.net/opencpn/opencpn/ubuntu jammy main" | tee -a /etc/apt/sources.list
                echo "deb-src [trusted=yes] https://ppa.launchpadcontent.net/opencpn/opencpn/ubuntu jammy main" | tee -a /etc/apt/sources.list
                apt-get -y --allow-unauthenticated update
EOF$delimstrnum
                $delimstrnum=$(($delimstrnum + 1))
            fi
            cat >> build.sh << EOF$delimstrnum
            apt-get -y --fix-missing --allow-change-held-packages --allow-unauthenticated install libwxgtk3.2-dev
EOF$delimstrnum
            $delimstrnum=$(($delimstrnum + 1))
        elif [ "$WX_VER" = "33" ]; then
            echo "building for WX33"
            if [ "$OCPN_TARGET" = "trixie" ] || [ "$OCPN_TARGET" = "forky" ] || [ "$OCPN_TARGET" = "bookworm" ]; then
                cat >> build.sh << EOF$delimstrnum
                echo "deb [trusted=yes] https://ppa.launchpadcontent.net/opencpn/opencpn/ubuntu noble main" | tee -a /etc/apt/sources.list
                echo "deb-src [trusted=yes] https://ppa.launchpadcontent.net/opencpn/opencpn/ubuntu noble main" | tee -a /etc/apt/sources.list
                apt-get -y --allow-unauthenticated update
EOF$delimstrnum
                $delimstrnum=$(($delimstrnum + 1))
            fi
            cat >> build.sh << EOF$delimstrnum
            apt-get -y --fix-missing --allow-change-held-packages --allow-unauthenticated install libwxgtk3.3-dev
EOF$delimstrnum
        fi
        if [ "$OCPN_TARGET" = "focal-armhf" ]; then
            cat >> build.sh << EOF$delimstrnum
            CMAKE_VERSION=3.20.5-0kitware1ubuntu20.04.1
            wget -O - https://apt.kitware.com/keys/kitware-archive-latest.asc --no-check-certificate 2>/dev/null | apt-key add -
            apt-add-repository 'deb https://apt.kitware.com/ubuntu/ focal main'
            apt-get --allow-unauthenticated update
            apt --allow-unauthenticated install cmake=$CMAKE_VERSION cmake-data=$CMAKE_VERSION
EOF$delimstrnum
            $delimstrnum=$(($delimstrnum + 1))
        else
            cat >> build.sh << EOF$delimstrnum
            apt install -y --allow-unauthenticated cmake
EOF$delimstrnum
            $delimstrnum=$(($delimstrnum + 1))
        fi
    else
        cat > build.sh << EOF$delimstrnum
        apt-get -qq --allow-unauthenticated update
        apt-get -y --no-install-recommends --allow-change-held-packages --allow-unauthenticated install \
        git cmake build-essential gettext wx-common libgtk2.0-dev libwxbase3.0-dev libwxgtk3.0-dev libbz2-dev libcurl4-openssl-dev libexpat1-dev libcairo2-dev libarchive-dev liblzma-dev libexif-dev lsb-release
EOF$delimstrnum
        $delimstrnum=$(($delimstrnum + 1))
    fi
fi

# Install extra build libs
ME=$(echo ${0##*/} | sed 's/\.sh//g')
EXTRA_LIBS=./ci/extras/extra_libs.txt
if test -f "$EXTRA_LIBS"; then
    while read line; do
        sudo apt-get install $line
    done < $EXTRA_LIBS
fi
EXTRA_LIBS=./ci/extras/${ME}_extra_libs.txt
if test -f "$EXTRA_LIBS"; then
    while read line; do
        sudo apt-get install $line
    done < $EXTRA_LIBS
fi

cat build.sh

if type nproc &> /dev/null
then
    BUILD_FLAGS="-j"$(nproc)
fi

docker exec -ti \
    $DOCKER_CONTAINER_ID /bin/bash -xec "bash -xe ci-source/build.sh; rm -rf ci-source/build; mkdir ci-source/build; cd ci-source/build; cmake ..; make $BUILD_FLAGS; make package; chmod -R a+rw ../build;"

echo "Stopping"
docker ps -a
docker stop $DOCKER_CONTAINER_ID
docker rm -v $DOCKER_CONTAINER_ID

