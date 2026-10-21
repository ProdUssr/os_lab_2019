all: parallel_sum

libfind_sum.a: find_sum.o
	ar rcs libfind_sum.a find_sum.o

find_sum.o: find_sum.c find_sum.h
	gcc -I. -Wall -Wextra -std=c11 -g -pthread -c find_sum.c -o find_sum.o

utils.o: utils.c utils.h
	gcc -I. -Wall -Wextra -std=c11 -g -pthread -c utils.c -o utils.o

parallel_sum.o: parallel_sum.c find_sum.h utils.h
	gcc -I. -Wall -Wextra -std=c11 -g -pthread -c parallel_sum.c -o parallel_sum.o

parallel_sum: parallel_sum.o utils.o libfind_sum.a
	gcc -I. -Wall -Wextra -std=c11 -g -pthread -o parallel_sum parallel_sum.o utils.o -L. -lfind_sum

clean:
	rm -f find_sum.o utils.o parallel_sum.o libfind_sum.a parallel_sum