#include <stdio.h>
#include <stdlib.h>
#include <pthread.h>
#include <unistd.h>

// Объявляем два мьютекса
pthread_mutex_t mutex1 = PTHREAD_MUTEX_INITIALIZER;
pthread_mutex_t mutex2 = PTHREAD_MUTEX_INITIALIZER;

// Функция для первого потока
void* thread1_func(void* arg) {
    pthread_mutex_lock(&mutex1);
    printf("Поток 1: захватил mutex1.\n");

    // Имитируем работу, чтобы Поток 2 успел захватить mutex2
    sleep(1);

    printf("Поток 1: пытается захватить mutex2...\n");
    pthread_mutex_lock(&mutex2); // <--- ЗДЕСЬ ПРОИЗОЙДЕТ ЗАВИСАНИЕ
    printf("Поток 1: захватил mutex2.\n");

    // Освобождение ресурсов (код никогда не дойдет до этого места)
    pthread_mutex_unlock(&mutex2);
    pthread_mutex_unlock(&mutex1);
    return NULL;
}

// Функция для второго потока
void* thread2_func(void* arg) {
    pthread_mutex_lock(&mutex2);
    printf("Поток 2: захватил mutex2.\n");

    // Имитируем работу, чтобы Поток 1 успел захватить mutex1
    sleep(1);

    printf("Поток 2: пытается захватить mutex1...\n");
    pthread_mutex_lock(&mutex1); // <--- И ЗДЕСЬ ТОЖЕ ЗАВИСАНИЕ
    printf("Поток 2: захватил mutex1.\n");

    // Освобождение ресурсов (код никогда не дойдет до этого места)
    pthread_mutex_unlock(&mutex1);
    pthread_mutex_unlock(&mutex2);
    return NULL;
}

int main() {
    pthread_t t1, t2;

    // Создаем два потока
    if (pthread_create(&t1, NULL, thread1_func, NULL) != 0) {
        perror("Ошибка создания потока 1");
        return 1;
    }
    if (pthread_create(&t2, NULL, thread2_func, NULL) != 0) {
        perror("Ошибка создания потока 2");
        return 1;
    }

    printf("Ждём завершение потоков\n");
    // Ждем завершения потоков (программа зависнет на этом этапе)
    pthread_join(t1, NULL);
    pthread_join(t2, NULL);

    printf("Программа успешно завершена!\n"); // Эта строка никогда не выведется
    return 0;
}
