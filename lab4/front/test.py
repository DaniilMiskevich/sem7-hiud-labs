from kafka import KafkaConsumer, TopicPartition

c = KafkaConsumer('metrics.stream',
                  bootstrap_servers='192.168.122.163:9092',
                  group_id='group-variant-6',
                  auto_offset_reset='earliest')

# Trigger assignment (first poll or next() does this lazily)
_ = next(c, None)  # consume one msg to force join/assignment

print("Subscribed topics:", c.subscription())
print("Assigned partitions:", c.assignment())
print("Partitions for topic:", c.partitions_for_topic('my-topic'))

for tp in c.assignment():
    print(f"  {tp.topic}-{tp.partition}: "
          f"position={c.position(tp)}, highwater={c.highwater(tp)}")   
