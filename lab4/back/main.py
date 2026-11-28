import json
import math
import random
import time

from kafka import KafkaProducer

import config


def build_producer() -> KafkaProducer:
    return KafkaProducer(
        bootstrap_servers=config.BOOTSTRAP_SERVERS,
        value_serializer=lambda payload: json.dumps(payload).encode("utf-8"),
    )


def build_telemetry_sample(simulation_time_seconds: float) -> dict:
    primary_value = 50.0 + 15.0 * math.sin(simulation_time_seconds * 0.5) + random.gauss(0.0, 1.5)
    secondary_value = primary_value * 1.8 + random.gauss(0.0, 3.0)
    if random.random() < config.ANOMALY_PROBABILITY:
        primary_value += random.choice([-35.0, 40.0])
    return {
        "timestamp": time.time(),
        "device_id": config.DEVICE_ID,
        "value_primary": round(primary_value, 3),
        "value_secondary": round(secondary_value, 3),
        "status": "ANOMALY" if abs(primary_value - 50.0) > 30.0 else "NORMAL",
    }


def run_telemetry_stream() -> None:
    producer = build_producer()
    print(f"Поток телеметрии: {config.BOOTSTRAP_SERVERS} -> топик {config.TOPIC_NAME}. Ctrl+C — остановка.")
    simulation_time_seconds = 0.0
    try:
        while True:
            producer.send(config.TOPIC_NAME, value=build_telemetry_sample(simulation_time_seconds))
            producer.flush()
            simulation_time_seconds += config.MESSAGE_INTERVAL_SECONDS
            time.sleep(config.MESSAGE_INTERVAL_SECONDS)
    except KeyboardInterrupt:
        print("Генератор остановлен.")
    finally:
        producer.close()


if __name__ == "__main__":
    run_telemetry_stream()
