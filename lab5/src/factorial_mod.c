#include <errno.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>

#include <getopt.h>

/* Диапазон [start; end] включительно и модуль */
typedef struct {
    int start;
    int end;
    long long mod;
} Range;

long long common = 1;              /* общий результат, важно: начинаем с 1 */
pthread_mutex_t mut = PTHREAD_MUTEX_INITIALIZER;

void *compute_part_factorial(void *arg) {
    Range *r = (Range *)arg;
    long long local = 1;

    for (int i = r->start; i <= r->end; i++) {
        local = (local * i) % r->mod;
    }

    pthread_mutex_lock(&mut);
    common = (common * local) % r->mod;
    pthread_mutex_unlock(&mut);

    return NULL;
}

int main(int argc, char **argv) {
    int k = -1;
    int pnum = -1;
    int mod = -1;

    while (1) {
        static struct option options[] = {{"k", required_argument, 0, 0},
                                          {"pnum", required_argument, 0, 0},
                                          {"mod", required_argument, 0, 0},
                                          {0, 0, 0, 0}};

        int option_index = 0;
        int c = getopt_long(argc, argv, "f", options, &option_index);

        if (c == -1) break;

        switch (c) {
            case 0:
                switch (option_index) {
                    case 0:
                        k = atoi(optarg);
                        if (k <= 0) {
                            printf("k is a positive number\n");
                            return 1;
                        }
                        break;
                    case 1:
                        pnum = atoi(optarg);
                        if (pnum <= 0) {
                            printf("pnum is a positive number\n");
                            return 1;
                        }
                        break;
                    case 2:
                        mod = atoi(optarg);        /* исправлено: было pnum */
                        if (mod <= 0) {
                            printf("mod is a positive number\n");
                            return 1;
                        }
                        break;
                    default:
                        printf("Index %d is out of options\n", option_index);
                }
                break;

            default:
                printf("getopt returned character code 0%o?\n", c);
        }
    }

    if (optind < argc) {
        printf("Has at least one no option argument\n");
        return 1;
    }

    if (k == -1 || mod == -1 || pnum == -1) {
        printf("Usage: %s --k \"num\" --pnum \"num\" --mod \"num\"\n", argv[0]);
        return 1;
    }

    pthread_t threads[pnum];
    Range ranges[pnum];

    /* Делим отрезок [1; k] на pnum последовательных частей */
    int base = k / pnum;
    int rem = k % pnum;
    int offset = 1;

    for (int t = 0; t < pnum; t++) {
        int cnt = base + (t < rem ? 1 : 0);
        ranges[t].start = offset;
        ranges[t].end = offset + cnt - 1;   /* включительно */
        ranges[t].mod = mod;
        offset += cnt;
    }

    /* Запуск потоков */
    for (int t = 0; t < pnum; t++) {
        if (pthread_create(&threads[t], NULL,
                           compute_part_factorial, &ranges[t]) != 0) {
            perror("pthread_create");
            exit(1);
        }
    }

    /* Ожидание завершения */
    for (int t = 0; t < pnum; t++) {
        if (pthread_join(threads[t], NULL) != 0) {
            perror("pthread_join");
            exit(1);
        }
    }

    printf("Factorial of %d in %d threads by mod %d = %lld\n",
           k, pnum, mod, common);

    pthread_mutex_destroy(&mut);
    return 0;
}