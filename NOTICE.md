# Credits and third-party notices

Local work is covered by [LICENSE](LICENSE). The [LexRag reference implementation](https://github.com/satkr22/LexRag) by Satyam Kumar is acknowledged separately. For portions derived from that project, retain the [upstream notice](https://github.com/satkr22/LexRag/blob/main/LICENSE) below. Earlier file-level provenance remains unverified.

The software license does not establish distribution rights for legal material, embedding models, hosted services or third-party libraries. Review their separate terms before distributing data or model files.

## Reference project

MIT License

Copyright (c) 2026 Satyam Kumar

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
## Data, models and media

The software archive includes a [local evaluation set](backend/tests/everyday.tsv) and scripted UI captures using a synthetic account. It excludes the statute corpus, historical generated datasets, model weights and tokenizer files. Check the licenses and provenance of each artifact before transferring it.

- Dense retrieval uses [BGE-small-en-v1.5](https://huggingface.co/BAAI/bge-small-en-v1.5) and its [Qdrant ONNX export](https://huggingface.co/Qdrant/bge-small-en-v1.5-onnx-Q). Both model cards list MIT.
- The [Qdrant BM25 model card](https://huggingface.co/Qdrant/bm25) lists Apache-2.0.
- The optional historical dataset generator references [GSMS-B Indian Legal QA](https://huggingface.co/datasets/GSMS-B/Indian-Legal-QA-BNS-BNSS-BSA). Its card lists Apache-2.0. Check source rights and preserve applicable notices before sharing any derived data.
- Dependency licenses apply separately to installed packages and compiled distributions.

## Vite template

The frontend favicon comes from the [Vite React template](https://github.com/vitejs/vite/tree/main/packages/create-vite/template-react/public). The [Vite license](https://github.com/vitejs/vite/blob/main/LICENSE) follows.

MIT License

Copyright (c) 2019-present, VoidZero Inc. and Vite contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
