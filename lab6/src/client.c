#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include <errno.h>
#include <getopt.h>
#include <netdb.h>
#include <netinet/in.h>
#include <netinet/ip.h>
#include <sys/socket.h>
#include <sys/types.h>
#include <pthread.h>

#include "libmodulo.h" // Подключаем нашу библиотеку

struct Server {
  char ip[255];
  int port;
};

// Структура для передачи данных в поток общения с одним сервером
struct TaskArgs {
  struct Server server;
  uint64_t begin;
  uint64_t end;
  uint64_t mod;
  uint64_t result; // Сюда поток запишет ответ от сервера
};

bool ConvertStringToUI64(const char *str, uint64_t *val) {
  char *end = NULL;
  unsigned long long i = strtoull(str, &end, 10);
  if (errno == ERANGE) {
    fprintf(stderr, "Out of uint64_t range: %s\n", str);
    return false;
  }
  if (errno != 0)
    return false;

  *val = i;
  return true;
}

// Функция потока: подключается к своему серверу, отправляет задачу и ждет ответ
void *ProcessServer(void *arg) {
  struct TaskArgs *targs = (struct TaskArgs *)arg;

  struct hostent *hostname = gethostbyname(targs->server.ip);
  if (hostname == NULL) {
    fprintf(stderr, "gethostbyname failed with %s\n", targs->server.ip);
    exit(1);
  }

  struct sockaddr_in server;
  server.sin_family = AF_INET;
  server.sin_port = htons(targs->server.port);
  server.sin_addr.s_addr = *((unsigned long *)hostname->h_addr);

  int sck = socket(AF_INET, SOCK_STREAM, 0);
  if (sck < 0) {
    fprintf(stderr, "Socket creation failed!\n");
    exit(1);
  }

  if (connect(sck, (struct sockaddr *)&server, sizeof(server)) < 0) {
    fprintf(stderr, "Connection failed to %s:%d\n", targs->server.ip, targs->server.port);
    exit(1);
  }

  char task[sizeof(uint64_t) * 3];
  memcpy(task, &targs->begin, sizeof(uint64_t));
  memcpy(task + sizeof(uint64_t), &targs->end, sizeof(uint64_t));
  memcpy(task + 2 * sizeof(uint64_t), &targs->mod, sizeof(uint64_t));

  if (send(sck, task, sizeof(task), 0) < 0) {
    fprintf(stderr, "Send failed\n");
    exit(1);
  }

  char response[sizeof(uint64_t)];
  if (recv(sck, response, sizeof(response), 0) < 0) {
    fprintf(stderr, "Receive failed\n");
    exit(1);
  }

  memcpy(&targs->result, response, sizeof(uint64_t));
  close(sck);
  return NULL;
}

int main(int argc, char **argv) {
  uint64_t k = 0;
  uint64_t mod = 0;
  bool k_set = false;
  bool mod_set = false;
  // 255 байт — стандартная максимальная длина имени файла в файловых системах (NAME_MAX)
  char servers[255] = {'\0'};

  while (true) {
    static struct option options[] = {{"k", required_argument, 0, 0},
                                      {"mod", required_argument, 0, 0},
                                      {"servers", required_argument, 0, 0},
                                      {0, 0, 0, 0}};

    int option_index = 0;
    int c = getopt_long(argc, argv, "", options, &option_index);

    if (c == -1)
      break;

    switch (c) {
    case 0: {
      switch (option_index) {
      case 0:
        if (ConvertStringToUI64(optarg, &k)) k_set = true;
        break;
      case 1:
        if (ConvertStringToUI64(optarg, &mod)) mod_set = true;
        break;
      case 2:
        strncpy(servers, optarg, sizeof(servers) - 1);
        break;
      default:
        printf("Index %d is out of options\n", option_index);
      }
    } break;

    case '?':
      printf("Arguments error\n");
      break;
    default:
      fprintf(stderr, "getopt returned character code 0%o?\n", c);
    }
  }

  if (!k_set || !mod_set || !strlen(servers)) {
    fprintf(stderr, "Using: %s --k 1000 --mod 5 --servers /path/to/file\n", argv[0]);
    return 1;
  }

  // Читаем список серверов из файла
  FILE *fp = fopen(servers, "r");
  if (fp == NULL) {
    perror("Failed to open servers file");
    return 1;
  }

  unsigned int servers_num = 0;
  struct Server *to = NULL;
  char ip_buf[255];
  int port_buf;

  // Считываем строки формата ip:port
  while (fscanf(fp, "%254[^:]:%d\n", ip_buf, &port_buf) == 2) {
    servers_num++;
    to = realloc(to, sizeof(struct Server) * servers_num);
    strcpy(to[servers_num - 1].ip, ip_buf);
    to[servers_num - 1].port = port_buf;
  }
  fclose(fp);

  if (servers_num == 0) {
    fprintf(stderr, "No valid servers found in file\n");
    return 1;
  }

  // Подготавливаем потоки и делим диапазон [1; k] между серверами
  pthread_t threads[servers_num];
  struct TaskArgs tasks[servers_num];

  uint64_t base = k / servers_num;
  uint64_t rem = k % servers_num;
  uint64_t current = 1;

  for (unsigned int i = 0; i < servers_num; i++) {
    uint64_t count = base + (i < rem ? 1 : 0);
    tasks[i].server = to[i];
    tasks[i].begin = current;
    tasks[i].end = current + count - 1;
    tasks[i].mod = mod;
    tasks[i].result = 1;
    current += count;

    if (pthread_create(&threads[i], NULL, ProcessServer, (void *)&tasks[i]) != 0) {
      perror("pthread_create failed");
      return 1;
    }
  }

  // Ждем завершения всех потоков и перемножаем их результаты по модулю
  uint64_t total_answer = 1;
  for (unsigned int i = 0; i < servers_num; i++) {
    pthread_join(threads[i], NULL);
    total_answer = MultModulo(total_answer, tasks[i].result, mod);
  }

  printf("answer: %llu\n", (unsigned long long)total_answer);

  free(to);
  return 0;
}
