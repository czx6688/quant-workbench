FROM public.ecr.aws/docker/library/python:3.10-slim@sha256:6ff506466f8b1e981719b468cc0023b8ef000b983cdec0eafe119d01f379e31d
RUN apt-get update && apt-get install -y --no-install-recommends git build-essential && rm -rf /var/lib/apt/lists/*
COPY constraints-linux310.txt /opt/research/constraints.txt
RUN pip install --no-cache-dir -c /opt/research/constraints.txt "rdagent @ git+https://github.com/microsoft/RD-Agent.git@484776c211e4fbbeef03e0ec00d6bbee7362a4f4"
COPY service.py /opt/research/service.py
ENV HOME=/tmp PYTHONDONTWRITEBYTECODE=1 LOG_LLM_CHAT_CONTENT=false
WORKDIR /tmp
COPY LICENSE.upstream /usr/share/doc/rdagent/LICENSE
USER 10001:10001
ENTRYPOINT ["python","/opt/research/service.py"]
