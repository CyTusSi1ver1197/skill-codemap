using Microsoft.AspNetCore.Mvc;

namespace WebMVC.Controllers
{
    public class OrdersController : Controller
    {
        public IActionResult Index()
        {
            return View();
        }

        public IActionResult Detail(int id)
        {
            return View("Detail");
        }
    }
}
