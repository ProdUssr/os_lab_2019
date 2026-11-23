CC = gcc
CFLAGS = -Wall -Wextra -pthread

all: client server

# Собираем статическую библиотеку libmodulo.a
libmodulo.a: libmodulo.c libmodulo.h
	$(CC) $(CFLAGS) -c libmodulo.c -o libmodulo.o
	ar rcs libmodulo.a libmodulo.o

# Собираем клиент и прилинковываем библиотеку (-L. -lmodulo)
client: client.c libmodulo.a
	$(CC) $(CFLAGS) client.c -L. -lmodulo -o client

# Собираем сервер и прилинковываем библиотеку
server: server.c libmodulo.a
	$(CC) $(CFLAGS) server.c -L. -lmodulo -o server

clean:
	rm -f *.o *.a client server
