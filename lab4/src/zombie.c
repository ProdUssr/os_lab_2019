#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <sys/wait.h>

int main() {
    pid_t pid = fork();
    if (pid == 0) {
        // Ребёнок
        printf("Child PID = %d, PPID = %d\n", getpid(), getppid());
        exit(0); 
    } else {
        // Родитель
        printf("Parent PID = %d. Child PID = %d\n", getpid(), pid);
        sleep(30);  
    }
    return 0;
}