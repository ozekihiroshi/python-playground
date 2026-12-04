FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MPLBACKEND=Agg \
    MPLCONFIGDIR=/tmp/mpl \
    OPENBLAS_NUM_THREADS=1 \
    OMP_NUM_THREADS=1 \
    MKL_NUM_THREADS=1 \
    HOME=/tmp

RUN set -eux; \
    apt-get update; \
    apt-get install -y --no-install-recommends fonts-ipafont-gothic; \
    rm -rf /var/lib/apt/lists/*; \
    pip install --no-cache-dir \
      pandas==2.2.3 \
      matplotlib==3.10.1 \
      openpyxl==3.1.5 \
      pytest==8.3.5

ENV MPLCONFIGDIR=/opt/mplconfig
RUN mkdir -p /opt/mplconfig \
    && python3 -c "import matplotlib; matplotlib.use('Agg'); import matplotlib.font_manager as fm; fm._load_fontmanager(try_read_cache=False)" \
    && chmod -R a+rX /opt/mplconfig

WORKDIR /opt/runner
COPY run_notebook.py /opt/runner/run_notebook.py
COPY materials/data/ /opt/materials/data/
COPY materials/projects/ /opt/materials/projects/

RUN chmod 0555 /opt/runner/run_notebook.py \
    && chmod -R a+rX /opt/materials

USER 65534:65534
ENTRYPOINT ["python3", "/opt/runner/run_notebook.py"]
