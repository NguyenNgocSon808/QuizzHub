CC := gcc
CFLAGS := -std=c99 -Wall -Wextra -Werror -pedantic -O2 -pthread
LDFLAGS := -pthread
PORT ?= 5050
PYTHON ?= python3
ifeq ($(OS),Windows_NT)
EXE := .exe
PYTHON := python
LDFLAGS += -lws2_32
CLIENT_LIB := ../client/native/quizzhub_transport.dll
CLIENT_FLAGS := -shared -lws2_32
else
EXE :=
CLIENT_LIB := ../client/native/libquizzhub_transport.so
CLIENT_FLAGS := -shared -fPIC
endif
TARGET := build/quizzhub-server$(EXE)

.DEFAULT_GOAL := all
all: $(TARGET) $(CLIENT_LIB)

build:
	$(PYTHON) -c "import pathlib; pathlib.Path('build').mkdir(exist_ok=True)"

$(TARGET): src/gateway.c | build
	$(CC) $(CFLAGS) $< -o $@ $(LDFLAGS)

$(CLIENT_LIB): ../client/native/transport.c
	$(CC) $(CFLAGS) $< -o $@ $(CLIENT_FLAGS)

run: all
	./$(TARGET) $(PORT)

test: all
	$(PYTHON) -m unittest discover -s tests -p "test_*.py" -v

clean:
	$(PYTHON) -c "import shutil; shutil.rmtree('build', ignore_errors=True)"
	$(PYTHON) -c "from pathlib import Path; Path('$(CLIENT_LIB)').unlink(missing_ok=True)"

.PHONY: all run test clean
