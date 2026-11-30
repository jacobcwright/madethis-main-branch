FROM python:3.12-slim
COPY gate.py /app/gate.py
RUN printf '#!/bin/sh\nexec python /app/gate.py "$@"\n' > /usr/local/bin/gate && chmod +x /usr/local/bin/gate
CMD ["gate", "/input", "/output"]
