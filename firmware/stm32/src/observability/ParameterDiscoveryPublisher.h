#pragma once

#include "observability/ParameterDiscoverySerializer.h"
#include "observability/RegistryDiscoveryPublisher.h"

using ParameterDiscoveryPublisher = RegistryDiscoveryPublisher<
    kControlParameterCount, controlParameterRegistry, serializeControlParameterDescriptor>;
