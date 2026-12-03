/* Stand-ins written from memory of the standalone BSP, only so board_link.c's baud setup gets a syntax check on a PC. */
#include <stdint.h>
typedef uint16_t u16;
#define XPAR_XUARTPS_NUM_INSTANCES 1
#define STDOUT_BASEADDRESS 0xE0001000u
#define XST_SUCCESS 0
