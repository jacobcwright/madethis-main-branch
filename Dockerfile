FROM python:3.12-slim
WORKDIR /app
COPY gate.py /app/gate.py
# `gate /input /output` must work: we run the image with --entrypoint gate
RUN printf '#!/bin/sh\nexec python3 /app/gate.py "$@"\n' > /usr/local/bin/gate && chmod +x /usr/local/bin/gate
CMD ["gate", "/input", "/output"]
