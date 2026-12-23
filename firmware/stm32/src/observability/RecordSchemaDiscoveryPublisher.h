#pragma once

#include "observability/RecordSchemaRegistry.h"
#include "observability/RegistryDiscoveryPublisher.h"

using RecordSchemaDiscoveryPublisher = IndexedDiscoveryPublisher<
    kRecordSchemaDiscoveryCount, serializeRecordSchemaDiscoveryAt>;
