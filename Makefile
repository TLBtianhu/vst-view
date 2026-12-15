CXX = clang++
CXXFLAGS = -O2 -std=c++17 -mmacosx-version-min=14.4 -fobjc-arc -Wall -Wextra -Ivendor
FRAMEWORKS = -framework Cocoa -framework ScreenCaptureKit -framework QuartzCore
.PHONY: all test
all: build/vst-render
build/vst-render: native/renderer.mm native/host.hpp Makefile $(wildcard vendor/pluginterfaces/*/*.h)
	mkdir -p build
	$(CXX) $(CXXFLAGS) native/renderer.mm $(FRAMEWORKS) -o $@
test: all
	.venv/bin/python -m unittest discover -s tests -v
