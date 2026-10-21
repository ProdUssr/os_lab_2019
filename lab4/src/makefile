CC=gcc
CFLAGS=-I.

all: parallel_min_max_with_alarm virtual_memory

virtual_memory :
	$(CC) -o virtual_memory process_memory.c $(CFLAGS)

parallel_min_max_with_alarm : utils.o find_min_max.o utils.h find_min_max.h
	$(CC) -o parallel_min_max_with_alarm utils.o find_min_max.o parallel_min_max.c $(CFLAGS)

utils.o : utils.h
	$(CC) -o utils.o -c utils.c $(CFLAGS)

find_min_max.o : utils.h find_min_max.h
	$(CC) -o find_min_max.o -c find_min_max.c $(CFLAGS)

clean :
	rm utils.o find_min_max.o virtual_memory parallel_min_max_with_alarm
