/* GRBL'nin kendi gcode.c + motion_control.c'si; planlayıcı çağrısını iz dosyasına yazar. */
#include <string.h>
#include <stdio.h>
#include "../grbl.h"
#include "../nuts_bolts.h"
#include "../planner.h"
uint8_t __wrap_plan_buffer_line(float *t, plan_line_data_t *p){
  int i; int same=1; int32_t s[N_AXIS];
  for(i=0;i<N_AXIS;i++){ s[i]=lround(t[i]*settings.steps_per_mm[i]); if(s[i]!=sys_position[i]) same=0; }
  fprintf(stderr,"%s %.5f %.5f %.5f F%.3f S%.1f %s\n",(p->condition&PL_COND_FLAG_RAPID_MOTION)?"RAPID":"FEED",
    t[0],t[1],t[2],p->feed_rate,p->spindle_speed,(p->condition&PL_COND_FLAG_SPINDLE_CW)?"CW":"OFF");
  for(i=0;i<N_AXIS;i++) sys_position[i]=s[i];
  return same?PLAN_EMPTY_BLOCK:PLAN_OK;
}
void __wrap_spindle_sync(uint8_t st,float rpm){ fprintf(stderr,"SPINDLE %d %.1f\n",st,rpm); }
void __wrap_mc_dwell(float s){ fprintf(stderr,"DWELL %.3f\n",s); }
void __wrap_protocol_buffer_synchronize(void){}
void __wrap_protocol_auto_cycle_start(void){}
static FILE *g; static int satir=1; int hata=0;
uint8_t serial_read(void){ int c=fgetc(g); if(c==EOF){ sys.abort=1; return SERIAL_NO_DATA; } return c; }
void serial_write(uint8_t d){ fputc(d,stdout); }
void serial_reset_read_buffer(void){} void serial_init(void){}
uint8_t serial_get_rx_buffer_count(void){return 0;} uint8_t serial_get_rx_buffer_available(void){return 0;}
void _delay_ms(int i){} void _delay_us(int i){}
void __wrap_protocol_execute_realtime(void){}
void __wrap_system_set_exec_state_flag(uint8_t m){ if(m&EXEC_FEED_HOLD) fprintf(stderr,"PAUSE\n"); }
void __wrap_report_status_message(uint8_t s){ if(s){ fprintf(stderr,"ERROR line=%d code=%d\n",satir,s); hata=1; } satir++; }
void __wrap_report_feedback_message(uint8_t m){ fprintf(stderr,"MSG %d\n",m); }
volatile io_sim_t io; system_t sys;
int main(int c,char**v){ g=fopen(v[1],"r"); if(!g) return 2;
  settings_restore(SETTINGS_RESTORE_ALL); settings_init();
  int i; for(i=0;i<N_AXIS;i++){ settings.steps_per_mm[i]=800; settings.max_travel[i]=-1000; }
  settings.rpm_max=24000; settings.rpm_min=0;
  memset(&sys,0,sizeof sys); sys.f_override=100; sys.r_override=100; sys.spindle_speed_ovr=100;
  memset(sys_position,0,sizeof(sys_position)); gc_init(); plan_reset(); satir=1;
  protocol_main_loop(); return hata; }
