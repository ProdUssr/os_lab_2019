#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <getopt.h>
#include <pthread.h>
#include <sys/time.h>

#include "find_sum.h"
#include "utils.h"

struct SumArgs {
  int *array;
  unsigned int begin;
  unsigned int end;
  long long result;    
};

void *ThreadSum(void *args) {
  struct SumArgs *a = (struct SumArgs *)args;
  a->result = GetSum(a->array, a->begin, a->end);
  return NULL;
}

int main(int argc, char **argv) {
  uint32_t threads_num = 0;
  uint32_t array_size = 0;
  uint32_t seed = 0;

  while (1) {
    static struct option options[] = {
        {"threads_num", required_argument, 0, 0},
        {"array_size",  required_argument, 0, 0},
        {"seed",        required_argument, 0, 0},
        {0, 0, 0, 0}};

    int option_index = 0;
    int c = getopt_long(argc, argv, "", options, &option_index);
    if (c == -1) break;

    switch (c) {
      case 0:
        switch (option_index) {
          case 0: threads_num = (uint32_t)atoi(optarg); break;
          case 1: array_size  = (uint32_t)atoi(optarg); break;
          case 2: seed        = (uint32_t)atoi(optarg); break;
          default: return 1;
        }
        break;
      case '?':
        return 1;
    }
  }

  if (threads_num == 0 || array_size == 0 || seed == 0) {
    fprintf(stderr,
            "Usage: %s --threads_num N --array_size A --seed S\n",
            argv[0]);
    return 1;
  }

  int *array = malloc(sizeof(int) * array_size);
  if (!array) { perror("malloc"); return 1; }
  GenerateArray(array, array_size, seed);

  pthread_t *threads = malloc(sizeof(pthread_t) * threads_num);
  struct SumArgs *args = malloc(sizeof(struct SumArgs) * threads_num);
  if (!threads || !args) { perror("malloc"); return 1; }

  unsigned int chunk = array_size / threads_num;

  struct timeval start, finish;
  gettimeofday(&start, NULL);

  for (uint32_t i = 0; i < threads_num; i++) {
    args[i].array = array;
    args[i].begin = i * chunk;
    args[i].end  = (i == threads_num - 1) ? array_size : (i + 1) * chunk;
    args[i].result = 0;

    if (pthread_create(&threads[i], NULL, ThreadSum, &args[i]) != 0) {
      fprintf(stderr, "Error: pthread_create failed!\n");
      return 1;
    }
  }

  long long total_sum = 0;
  for (uint32_t i = 0; i < threads_num; i++) {
    pthread_join(threads[i], NULL);
    total_sum += args[i].result;
  }

  gettimeofday(&finish, NULL);
  double elapsed_ms =
      (finish.tv_sec  - start.tv_sec)  * 1000.0 +
      (finish.tv_usec - start.tv_usec) / 1000.0;

  printf("Total: %lld\n", total_sum);
  printf("Elapsed time: %.3f ms\n", elapsed_ms);

  free(array);
  free(threads);
  free(args);
  return 0;
}