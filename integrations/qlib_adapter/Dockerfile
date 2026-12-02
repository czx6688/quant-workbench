FROM public.ecr.aws/docker/library/python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b
RUN apt-get update && apt-get install -y --no-install-recommends git build-essential libgomp1 && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir "pyqlib @ git+https://github.com/microsoft/qlib.git@54355232463878d2eebb91fe0ee5fa7fa1f5976c"
COPY integrations/qlib_adapter/*.py /app/integrations/qlib_adapter/
COPY backend/src/quant_workbench/mining/expression.py /app/backend/src/quant_workbench/mining/expression.py
COPY integrations/qlib_adapter/LICENSE.upstream /usr/share/doc/pyqlib/LICENSE
USER 10001:10001
ENV HOME=/output TMPDIR=/output PYTHONDONTWRITEBYTECODE=1
WORKDIR /output
ENTRYPOINT ["python","/app/integrations/qlib_adapter/worker.py","/output"]
