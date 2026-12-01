struct Tensor {
  int rows();
  int size();
};

int Tensor::size() { return rows() * rows(); }
int Tensor::rows() { return 4; }
__global__ void addKernel(float* a, int n) { int i = blockIdx.x; if (i < n) a[i] = a[i]; }
void launch(float* a, int n) { addKernel<<<16, 256>>>(a, n); }
