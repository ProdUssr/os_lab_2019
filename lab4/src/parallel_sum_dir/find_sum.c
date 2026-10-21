#include "find_sum.h"

long long GetSum(int *array, unsigned int begin, unsigned int end) {
  long long sum = 0;
  for(unsigned int i = begin; i < end; i++){
    sum += array[i];
  }
  return sum;
}
