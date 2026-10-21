#include <ctype.h>
#include <limits.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <signal.h>

#include <sys/time.h>
#include <sys/types.h>
#include <sys/wait.h>

#include <getopt.h>

#include "find_min_max.h"
#include "utils.h"

static pid_t *child_pids = NULL;
static int g_pnum = 0;
static volatile sig_atomic_t timeout_flag = 0;

void alarm_handler(int sig) {
    (void)sig;
    for (int i = 0; i < g_pnum; i++) {
        if (child_pids[i] > 0) {
            kill(child_pids[i], SIGKILL);
        }
    }
    timeout_flag = 1;
}

int main(int argc, char **argv) {
  int seed = -1;
  int array_size = -1;
  int pnum = -1;
  int timeout = -1;          
  bool with_files = false;

  while (true) {
    int current_optind = optind ? optind : 1;

    static struct option options[] = {{"seed", required_argument, 0, 0},
                                      {"array_size", required_argument, 0, 0},
                                      {"pnum", required_argument, 0, 0},
                                      {"timeout", optional_argument, 0, 0},
                                      {"by_files", no_argument, 0, 'f'},
                                      {0, 0, 0, 0}};

    int option_index = 0;
    int c = getopt_long(argc, argv, "f", options, &option_index);

    if (c == -1) break;

    switch (c) {
      case 0:
        switch (option_index) {
          case 0:
            seed = atoi(optarg);
            if (seed <= 0) {
              printf("seed is a positive number\n");
              return 1;
            }
            break;
          case 1:
            array_size = atoi(optarg);
            if (array_size <= 0) {
              printf("array_size is a positive number\n");
              return 1;
            }
            break;
          case 2:
            pnum = atoi(optarg);
            if (pnum <= 0) {
              printf("pnum is a positive number\n");
              return 1;
            }
            break;
          case 3:
            timeout = atoi(optarg);
            if (timeout <= 0) {
              printf("timeout is a positive number\n");
              return 1;
            }
            break;
          case 4:
            with_files = true;
            break;
          default:
            printf("Index %d is out of options\n", option_index);
        }
        break;
      case 'f':
        with_files = true;
        break;

      case '?':
        break;

      default:
        printf("getopt returned character code 0%o?\n", c);
    }
  }

  if (optind < argc) {
    printf("Has at least one no option argument\n");
    return 1;
  }

  if (seed == -1 || array_size == -1 || pnum == -1) {
    printf("Usage: %s --seed \"num\" --array_size \"num\" --pnum \"num\" "
           "[--timeout \"num\"] [--by_files]\n",
           argv[0]);
    return 1;
  }

  int *array = malloc(sizeof(int) * array_size);
  GenerateArray(array, array_size, seed);

  g_pnum = pnum;
  child_pids = calloc(pnum, sizeof(pid_t));

  int active_child_processes = 0;

  struct timeval start_time;
  gettimeofday(&start_time, NULL);

  int pipes[2 * pnum];
  if (!with_files) {
      for (int i = 0; i < pnum; i++) {
          if (pipe(&pipes[2 * i]) == -1) {
              perror("pipe");
              return 1;
          }
      }
  }

  for (int i = 0; i < pnum; i++) {
    pid_t child_pid = fork();
    if (child_pid >= 0) {
      // successful fork
      active_child_processes += 1;
      if (child_pid == 0) {
        int chunk = array_size / pnum;
        int start = i * chunk;
        int end = (i == pnum - 1) ? array_size : start + chunk;

        struct MinMax local = GetMinMax(array, start, end);

        if (with_files) {
            char name[64];
            snprintf(name, sizeof(name), "min_max_%d.bin", i);
            FILE *f = fopen(name, "wb");
            if (f) {
                fprintf(f, "%d %d\n", local.min, local.max);
                fclose(f);
            }
        } else {
            for (int j = 0; j < pnum; j++) {
                if (j != i) {
                    close(pipes[2 * j]);
                    close(pipes[2 * j + 1]);
                }
            }
            close(pipes[2 * i]);
            write(pipes[2 * i + 1], &local.min, sizeof(int));
            write(pipes[2 * i + 1], &local.max, sizeof(int));
            close(pipes[2 * i + 1]);
        }
        free(array);
        return 0;
      } else {
        child_pids[i] = child_pid;
      }

    } else {
      printf("Fork failed!\n");
      return 1;
    }
  }

  if (timeout > 0) {
      signal(SIGALRM, alarm_handler);
      alarm((unsigned int)timeout);
  }

  while (active_child_processes > 0) {
    int status;
    pid_t done = waitpid(-1, &status, 0);
    if (done > 0) {
        active_child_processes -= 1;
    }
  }

  if (timeout > 0) {
      alarm(0);
  }

  if (timeout_flag) {
      printf("Timeout exceeded! Children were killed.\n");
  }

  struct MinMax min_max;
  min_max.min = INT_MAX;
  min_max.max = INT_MIN;

  for (int i = 0; i < pnum; i++) {
    int min = INT_MAX;
    int max = INT_MIN;

    if (with_files) {
      char name[64];
      snprintf(name, sizeof(name), "min_max_%d.bin", i);
      FILE *f = fopen(name, "rb");
      if (f) {
          if (fscanf(f, "%d %d", &min, &max) != 2) {
              fclose(f);
              continue;
          }
          fclose(f);
      } else {
          continue;
      }
  } else {
      close(pipes[2 * i + 1]);
      ssize_t n1 = read(pipes[2 * i], &min, sizeof(int));
      ssize_t n2 = read(pipes[2 * i], &max, sizeof(int));
      close(pipes[2 * i]);
      if (n1 != (ssize_t)sizeof(int) || n2 != (ssize_t)sizeof(int)) {
          continue;
      }
  }

    if (min < min_max.min) min_max.min = min;
    if (max > min_max.max) min_max.max = max;
  }

  struct timeval finish_time;
  gettimeofday(&finish_time, NULL);

  double elapsed_time = (finish_time.tv_sec - start_time.tv_sec) * 1000.0;
  elapsed_time += (finish_time.tv_usec - start_time.tv_usec) / 1000.0;

  free(array);
  free(child_pids);

  printf("Min: %d\n", min_max.min);
  printf("Max: %d\n", min_max.max);
  printf("Elapsed time: %fms\n", elapsed_time);
  fflush(NULL);
  return 0;
}